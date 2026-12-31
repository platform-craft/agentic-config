"""Standalone stdlib loopback HTTP relay for scoped model requests and usage telemetry."""
from __future__ import annotations

import hmac
import json
import math
import socketserver
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus, client, server
from typing import NoReturn, Protocol, Self
from urllib import error, parse, request

MAX_BODY_BYTES, MAX_RESPONSE_BYTES, MAX_FLEET_BYTES = 2 * 1024 * 1024, 32 * 1024 * 1024, 1024 * 1024
RESIDENT_STATES, COLD_STATES = frozenset({"resident", "warm", "loaded", "ready"}), frozenset({"cold", "failed"})
ALLOWED_SAMPLER_KEYS = frozenset({"temperature", "top_p", "top_k", "min_p", "reasoning_effort", "presence_penalty", "frequency_penalty", "repetition_penalty", "seed"})
ALLOWED_CHAT_KEYS = ALLOWED_SAMPLER_KEYS | frozenset({"messages", "stream", "max_tokens", "max_completion_tokens", "stop", "tools", "tool_choice", "parallel_tool_calls", "response_format"})
_READ_CHUNK, _FLEET_TIMEOUT_S = 65536, 15.0
class RelayError(RuntimeError): ...
def strict_json_object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            msg = f"duplicate JSON object key: {key!r}"
            raise ValueError(msg)
        obj[key] = value
    return obj


def _decode_fleet_json(raw: bytes) -> object:
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=strict_json_object_pairs,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        _fail("fleet_malformed")


def _fail(message: str) -> NoReturn:
    raise RelayError(message)
class _Opener(Protocol):
    def open(self, fullurl: request.Request, *, timeout: float) -> client.HTTPResponse: ...
@dataclass(frozen=True)
class RelayConfig:
    upstream_url: str
    upstream_token: str
    allowed_model: str
    worker_token: str
    sampler_overrides: tuple[tuple[str, object], ...] = ()
    expose_fleet_guard: bool = False
    expected_models: tuple[str, ...] = ()
    allow_resident: tuple[str, ...] = ()
    expected_cards: tuple[tuple[str, tuple[int, ...]], ...] = ()
    max_body_bytes: int = MAX_BODY_BYTES
    max_response_bytes: int = MAX_RESPONSE_BYTES
    client_timeout_s: float = 30.0
    upstream_timeout_s: float = 300.0
class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object) -> None:
        return None
def no_proxy_opener() -> request.OpenerDirector:
    return request.build_opener(request.ProxyHandler({}), _NoRedirect())
def upstream_root(url: str) -> str:
    raw, p = url.strip(), parse.urlsplit(url.strip())
    if not raw.isprintable() or p.scheme not in ("http", "https") or not p.netloc or p.query or p.fragment or p.username is not None or p.password is not None:
        _fail("upstream_url must be a plain http(s) URL")
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/').removesuffix('/v1')}"
def validate_sampler_overrides(raw: Mapping[str, object]) -> tuple[tuple[str, object], ...]:
    if not isinstance(raw, Mapping) or any(not (k in ALLOWED_SAMPLER_KEYS and ((isinstance(v, str) and bool(v.strip())) if k == "reasoning_effort" else (isinstance(v, int) and not isinstance(v, bool)) if k in ("top_k", "seed") else (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))))) for k, v in raw.items()):
        _fail("invalid sampler_overrides")
    return tuple(sorted(raw.items()))
def reencode_chat_request(raw_bytes: bytes, allowed_model: str, sampler_overrides: tuple[tuple[str, object], ...] = ()) -> tuple[bytes, bool]:
    try:
        doc: object = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RelayError(exc.__class__.__name__) from exc
    if not isinstance(doc, dict) or doc.get("model") != allowed_model:
        _fail("model_not_allowed" if isinstance(doc, dict) else "non_object_json")
    if not isinstance(msgs := doc.get("messages"), list) or not msgs or not all(isinstance(m, dict) for m in msgs) or ("stream" in doc and type(doc["stream"]) is not bool):
        _fail("invalid_request")
    stream = bool(doc.get("stream", False))
    return json.dumps({"model": allowed_model, "messages": msgs, "stream": stream, **{k: doc[k] for k in ALLOWED_CHAT_KEYS - {"messages", "stream"} if k in doc and doc[k] is not None}, **({"stream_options": {"include_usage": True}} if stream else {}), **dict(sampler_overrides)}, ensure_ascii=False).encode("utf-8"), stream
def _nn(val: object) -> int:
    try:
        return 0 if val is None else n if not isinstance(val, bool) and isinstance(val, (int, str)) and (n := int(val)) >= 0 else _fail("fleet_bad_int")
    except ValueError as exc:
        raise RelayError(exc.__class__.__name__) from exc
def has_tp_schema(models: Mapping[str, Mapping[str, object]]) -> bool:
    return any(isinstance(tp := info.get("tp"), int) and not isinstance(tp, bool) and tp > 0 for info in models.values())
def is_virtual_alias(info: Mapping[str, object], cards: list[int], *, has_tp_schema: bool) -> bool:
    return has_tp_schema and info.get("tp") is None and not info.get("file") and not cards
_CARD_NUM_FIELDS = ("free_bytes", "vram_free_gb", "vram_total_gb", "vram_used_gb", "queues")


def _card_id(val: object) -> int:
    if type(val) is int and val >= 0:
        return val
    if isinstance(val, str) and val.isascii() and val.isdigit():
        return int(val)
    _fail("fleet_bad_card")


def _parse_model_cards(info: Mapping[str, object]) -> list[int]:
    cards = [_card_id(c) for c in (info.get("cards") or [])]
    if len(set(cards)) != len(cards):
        _fail("fleet_invariant_failed")
    return sorted(cards)


def _check_tp_cards(info: Mapping[str, object], cards: list[int]) -> None:
    tp = info.get("tp")
    if tp is None:
        return
    if type(tp) is not int or tp <= 0 or len(cards) != tp:
        _fail("fleet_invariant_failed")


def _validate_card_invariants(
    by_id: dict[str, dict[str, object]],
    parsed: dict[str, tuple[list[int], int, int]],
    expected: tuple[str, ...],
    allow_set: set[str],
    expected_cards: tuple[tuple[str, tuple[int, ...]], ...],
) -> set[int]:
    exp_set = set(expected)
    for m in expected:
        _check_tp_cards(by_id[m], parsed[m][0])
    for m in allow_set:
        if m in by_id and str(by_id[m].get("state") or "") in RESIDENT_STATES:
            _check_tp_cards(by_id[m], parsed[m][0])
    for mid, req_cards in expected_cards:
        if mid not in exp_set or parsed[mid][0] != sorted(req_cards):
            _fail("fleet_invariant_failed")
    exp_card_list = [cid for m in expected for cid in parsed[m][0]]
    exp_cards = set(exp_card_list)
    if len(expected) > 1 and (
        any(not parsed[m][0] for m in expected) or len(exp_card_list) != len(exp_cards)
    ):
        _fail("fleet_invariant_failed")
    allow_cards = {cid for m in allow_set if m in parsed for cid in parsed[m][0]}
    if (allow_cards and any(not parsed[m][0] for m in expected)) or (exp_cards & allow_cards):
        _fail("fleet_invariant_failed")
    return exp_cards


def _explicit_card_id(item: Mapping[str, object]) -> int | None:
    for key in ("card", "index", "id"):
        if key in item:
            try:
                return _card_id(item[key])
            except RelayError:
                return None
    return None


def _sanitize_cards(doc: object, exp_cards: set[int]) -> list[dict[str, object]]:
    raw = doc.get("cards") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        raw = doc.get("gpus") if isinstance(doc, dict) else None
    if not isinstance(raw, list) or not exp_cards:
        return []
    out: list[dict[str, object]] = []
    seen_ids: set[int] = set()
    for item in raw:
        if not isinstance(item, dict):
            return []
        cid = _explicit_card_id(item)
        if cid is None or cid in seen_ids:
            return []
        seen_ids.add(cid)
        if cid not in exp_cards:
            continue
        row: dict[str, object] = {"card": cid}
        for key in _CARD_NUM_FIELDS:
            val = item.get(key)
            if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val)):
                row[key] = val
        out.append(row)
    return out


def _add_fleet_model(
    by_id: dict[str, dict[str, object]],
    raw_id: object,
    info: object,
) -> None:
    if not isinstance(raw_id, str) or not raw_id.strip() or not isinstance(info, dict):
        _fail("fleet_malformed")
    mid = raw_id.strip()
    if mid in by_id:
        _fail("fleet_malformed")
    by_id[mid] = info


def _parse_fleet_models(raw: object) -> dict[str, dict[str, object]]:
    by_id: dict[str, dict[str, object]] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            _add_fleet_model(by_id, k, v)
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                _fail("fleet_malformed")
            _add_fleet_model(by_id, item.get("id"), item)
    else:
        _fail("fleet_malformed")
    if not by_id or any(i.get("cards") is not None and not isinstance(i.get("cards"), list) for i in by_id.values()):
        _fail("fleet_malformed")
    return by_id


def _sanitize_fleet(
    doc: object,
    expected: tuple[str, ...],
    allow_resident: tuple[str, ...] = (),
    expected_cards: tuple[tuple[str, tuple[int, ...]], ...] = (),
) -> dict[str, object]:
    exp_set, allow_set = set(expected), set(allow_resident)
    if exp_set & allow_set:
        _fail("fleet_invariant_failed")
    raw = doc.get("models") if isinstance(doc, dict) else None
    by_id = _parse_fleet_models(raw)
    parsed = {m: (_parse_model_cards(i), max(_nn(i.get(k)) for k in ("in_flight", "active_requests", "active")), max(_nn(i.get(k)) for k in ("waiting", "queued_requests", "queued"))) for m, i in by_id.items()}
    tp_schema = has_tp_schema(by_id)
    bad_model = any(
        (str(by_id[m].get("state") or "") not in (COLD_STATES | RESIDENT_STATES) or (str(by_id[m].get("state") or "") in RESIDENT_STATES and not c))
        if m in allow_set
        else (by_id[m].get("pinned") or (m not in exp_set and (str(by_id[m].get("state") or "") not in ((COLD_STATES | RESIDENT_STATES) if is_virtual_alias(by_id[m], c, has_tp_schema=tp_schema) else COLD_STATES) or bool(c) or a > 0 or w > 0)))
        for m, (c, a, w) in parsed.items()
    )
    if bad_model or any(m not in by_id or str(by_id[m].get("state") or "") not in RESIDENT_STATES for m in expected):
        _fail("fleet_invariant_failed")
    exp_cards = _validate_card_invariants(by_id, parsed, expected, allow_set, expected_cards)
    return {
        "models": [
            {
                "id": m,
                "state": by_id[m].get("state"),
                "tp": by_id[m].get("tp"),
                "cards": parsed[m][0],
                "in_flight": parsed[m][1],
                "waiting": parsed[m][2],
                "loads": None if by_id[m].get("loads") is None else _nn(by_id[m].get("loads")),
                "unloads": None if by_id[m].get("unloads") is None else _nn(by_id[m].get("unloads")),
                "parks": None if by_id[m].get("parks") is None else _nn(by_id[m].get("parks")),
            }
            for m in expected
        ],
        "cards": _sanitize_cards(doc, exp_cards),
    }
class _ThreadingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    daemon_threads, allow_reuse_address = True, True
    relay: ScopedRelay
    upstream_root: str
class _RelayHandler(server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _ThreadingServer
    def setup(self) -> None:
        self.request.settimeout(self.server.relay.config.client_timeout_s)
        super().setup()
    def log_message(self, *_args: object) -> None:
        return
    def _head(self, status: int, headers: tuple[tuple[str, str], ...]) -> None:
        self.send_response(status)
        for k, v in (*headers, ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()
    def _send(self, status: int, payload: dict[str, object] | bytes) -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self._head(status, (("Content-Type", "application/json"), ("Content-Length", str(len(body)))))
        self.wfile.write(body)
    def _guard(self, expected_path: str, *, allow_x_api_key: bool, enabled: bool = True) -> bool:
        p, auth = parse.urlsplit(self.path), self.headers.get("Authorization", "")
        tok = auth[7:] if auth.startswith("Bearer ") else (self.headers.get("X-Api-Key", "") if allow_x_api_key else "")
        if enabled and not p.query and p.path == expected_path and tok and hmac.compare_digest(tok, self.server.relay.config.worker_token):
            return True
        self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
        return False
    def _call(self, path: str, method: str, timeout: float, on_resp: Callable[[client.HTTPResponse], None], data: bytes | None = None) -> None:
        hdrs = {**({"Content-Type": "application/json"} if data is not None else {}), **({"Authorization": f"Bearer {t}", "X-Api-Key": t} if (t := self.server.relay.config.upstream_token) else {})}
        self._headers_sent = False
        try:
            with self.server.relay.open_upstream(request.Request(self.server.upstream_root + path, data=data, method=method, headers=hdrs), timeout) as resp:  # noqa: S310
                on_resp(resp)
        except (RelayError, error.HTTPError, error.URLError, client.HTTPException, OSError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self.close_connection = True
            if isinstance(exc, error.HTTPError):
                exc.close()
            if not self._headers_sent:
                self._send(HTTPStatus.SERVICE_UNAVAILABLE if isinstance(exc, RelayError) else HTTPStatus.BAD_GATEWAY, {"error": "fleet_invariant_failed" if isinstance(exc, RelayError) else "upstream_error"})
    def _forward_chat(self, resp: client.HTTPResponse, *, is_stream: bool) -> None:
        cfg = self.server.relay.config
        if is_stream:
            self._headers_sent, total = True, 0
            self._head(HTTPStatus.OK, (("Content-Type", "text/event-stream"), ("Cache-Control", "no-cache")))
            while total <= cfg.max_response_bytes and (line := resp.readline(_READ_CHUNK) if hasattr(resp, "readline") else resp.read(8192)) and (total := total + len(line)) <= cfg.max_response_bytes:
                self.wfile.write(line)
                self.wfile.flush()
            return
        body = resp.read(cfg.max_response_bytes + 1)
        up_doc: object = {} if len(body) > cfg.max_response_bytes else json.loads(body.decode("utf-8"))
        self._send(resp.status, body) if len(body) <= cfg.max_response_bytes and isinstance(up_doc, dict) and up_doc.get("model") == cfg.allowed_model else self._send(HTTPStatus.BAD_GATEWAY, {"error": "upstream_response_invalid"})
    def do_GET(self) -> None:
        cfg = self.server.relay.config
        if self._guard("/admin/fleet", allow_x_api_key=True, enabled=cfg.expose_fleet_guard):
            self._call("/admin/fleet", "GET", min(_FLEET_TIMEOUT_S, cfg.upstream_timeout_s), lambda r: self._send(HTTPStatus.BAD_GATEWAY, {"error": "upstream_fleet_invalid"}) if r.status != HTTPStatus.OK or len(raw := r.read(MAX_FLEET_BYTES + 1)) > MAX_FLEET_BYTES else self._send(HTTPStatus.OK, _sanitize_fleet(_decode_fleet_json(raw), cfg.expected_models or (cfg.allowed_model,), cfg.allow_resident, cfg.expected_cards)))
    def do_POST(self) -> None:
        cfg = self.server.relay.config
        if self._guard("/v1/chat/completions", allow_x_api_key=False):
            if not (0 <= (length := int(raw_len) if (raw_len := self.headers.get("Content-Length") or "").isdigit() else -1) <= cfg.max_body_bytes):
                self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "body_too_large"})
            else:
                try:
                    payload, is_stream = reencode_chat_request(self.rfile.read(length), cfg.allowed_model, cfg.sampler_overrides)
                except RelayError as exc:
                    self._send(HTTPStatus.FORBIDDEN if str(exc) == "model_not_allowed" else HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                else:
                    self._call("/v1/chat/completions", "POST", cfg.upstream_timeout_s, lambda r: self._forward_chat(r, is_stream=is_stream), payload)
    def __getattr__(self, name: str) -> Callable[[], None]:
        return (lambda: self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})) if name.startswith("do_") else (_ for _ in ()).throw(AttributeError(name))
class ScopedRelay:
    """Loopback HTTP server isolating upstream credentials and enforcing chat scope."""
    def __init__(self, config: RelayConfig, *, opener_fn: Callable[[], _Opener] | None = None) -> None:
        self.config, self._opener_fn = config, opener_fn or no_proxy_opener
        self._server = _ThreadingServer(("127.0.0.1", 0), _RelayHandler)
        self._server.relay, self._server.upstream_root = self, upstream_root(config.upstream_url)
        self.root_url, self.base_url = (u := f"http://{self._server.server_address[0]}:{self._server.server_address[1]}"), f"{u}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
    def open_upstream(self, req: request.Request, timeout: float) -> client.HTTPResponse:
        return self._opener_fn().open(req, timeout=timeout)
    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)
    def __enter__(self) -> Self:
        return self
    def __exit__(self, *_args: object) -> None:
        self.close()
