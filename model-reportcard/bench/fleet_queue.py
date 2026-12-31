"""Fail-closed queue for loading, running, and unloading one Radiance model.

The queue owns fleet transitions around the mainline suite commands.  It checks
fleet state, disk headroom, and checkpoints before each transition, refuses to
unload busy or pinned models, and always attempts cleanup for a model it loaded.
Credentials are read at runtime and never printed.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import http.client
import inspect
import json
import math
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, NoReturn, Protocol

try:
    import matrix
    import relay
    import validate_results
except ImportError:  # pragma: no cover - direct script execution path
    from . import (
        matrix,
        relay,
        validate_results,
    )

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = Path(__file__).resolve().parent
_TMP_ROOT = Path("/", "tmp")
SANDBOX_ROOT = _TMP_ROOT / "model-reportcard"
RESIDENT_STATES = {"resident", "warm", "loaded", "ready"}
COLD_STATES = {"cold", "failed"}
IDLE_STATES = {"cold"} | RESIDENT_STATES
DEFAULT_MIN_FREE_GB = 2.0
DEFAULT_MIN_TMP_MB = 50.0
DEFAULT_LOAD_TIMEOUT_S = 900
DEFAULT_UNLOAD_TIMEOUT_S = 300
_MAX_RESPONSE_BYTES = 1024 * 1024
_TERMINATION_GRACE_S = 12.0
_MIN_PACK_MODELS = 2
_CHECKPOINT_VERSION_PACKED = 2
_RELAY_CARDS_ARITY = 3
HostName = Literal["radiance", "strata", "basalt"]
RelayFactory = Callable[..., relay.ScopedRelay]
CommandsForModel = Callable[[str, Path], list[tuple[str, list[str]]]]
_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')


class _Opener(Protocol):
    def open(self, fullurl: str, *, timeout: float) -> http.client.HTTPResponse: ...


def _fail(msg: str) -> NoReturn:
    raise QueueError(msg)


def _fail_from(msg: str, cause: BaseException | None) -> NoReturn:
    raise QueueError(msg) from cause


def _fail_unavailable(msg: str) -> NoReturn:
    raise ModelUnavailable(msg)


def _finite_number(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
    ):
        _fail_from(f"{name} must be a finite number", None)
    return float(value)


_CLIENT_CHILD_CODE = r"""
import http.client
import json
import sys
import urllib.error
import urllib.request

def _expected_length(headers, method, status):
    if method.upper() == "HEAD" or status in (204, 304):
        return None
    raw = headers.get("Content-Length") if headers is not None else None
    if raw is None:
        return None
    try:
        val = int(str(raw).strip())
        return val if val >= 0 else None
    except ValueError:
        return None

def _read_bounded(stream, max_bytes, expected_len):
    chunks = []
    total = 0
    while True:
        chunk = stream.read(min(65536, max_bytes + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            return "overflow", None
        chunks.append(chunk)
    if expected_len is not None and total < expected_len:
        return "eof", None
    return "ok", b"".join(chunks).decode("utf-8", errors="replace")

def main():
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    max_bytes = int(payload["max_bytes"])
    method = payload["method"]
    req = urllib.request.Request(
        payload["url"],
        method=method,
        headers={"X-Api-Key": payload["token"]},
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        type("_NoRedirect", (urllib.request.HTTPRedirectHandler,), {
            "redirect_request": lambda self, *a: None
        })(),
    )
    try:
        with opener.open(req, timeout=float(payload["timeout"])) as resp:
            exp = _expected_length(resp.headers, method, resp.status)
            kind, body = _read_bounded(resp, max_bytes, exp)
            if kind == "overflow":
                out = {"error": "overflow", "status": resp.status}
            elif kind == "eof":
                out = {"error": "transport", "type": "IncompleteRead"}
            else:
                out = {"status": resp.status, "body": body}
    except urllib.error.HTTPError as exc:
        try:
            exp = _expected_length(exc.headers, method, exc.code)
            if getattr(exc, "fp", None) is None:
                kind, body = ("eof", None) if exp else ("ok", "")
            else:
                kind, body = _read_bounded(exc, max_bytes, exp)
        finally:
            exc.close()
        if kind == "overflow":
            out = {"error": "overflow", "status": exc.code}
        elif kind == "eof":
            out = {"error": "transport", "type": "IncompleteRead"}
        else:
            out = {"status": exc.code, "body": body}
    except (OSError, urllib.error.URLError, http.client.HTTPException, ValueError) as exc:
        out = {"error": "transport", "type": exc.__class__.__name__}
    sys.stdout.write(json.dumps(out))

main()
"""


class QueueError(RuntimeError):
    """The queue refused a state transition or another safety check failed."""


class ModelUnavailable(QueueError):
    """A model load failed with an explicit out-of-memory unavailable state."""


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_comments(text: str) -> str:
    stripped = _COMMENT_RE.sub(
        lambda m: m.group(0) if m.group(0).startswith('"') else "",
        text,
    )
    return re.sub(r",(?=\s*[}\]])", "", stripped)


def load_radiance_endpoint() -> tuple[str, str]:
    """Read the Radiance URL and token from runtime configuration only."""
    override_file = os.environ.get("RADIANCE_API_KEY_FILE")
    override_url = os.environ.get("RADIANCE_BASE_URL")
    token = ""
    url = override_url or ""
    if override_file:
        token = Path(override_file).read_text(encoding="utf-8").strip()
    if not token or not url:
        cfg_path = Path.home() / ".config" / "opencode" / "opencode.jsonc"
        if not cfg_path.is_file():
            _fail("Radiance endpoint configuration is unavailable")
        doc = json.loads(strip_comments(cfg_path.read_text(encoding="utf-8")))
        settings = doc["providers"]["ai-server"]["settings"]
        url = url or str(settings["baseURL"])
        token = token or str(settings["apiKey"])
    if not url or not token:
        _fail("Radiance endpoint URL or token is empty")
    root = url.rstrip("/")
    root = root.removesuffix("/v1")
    return root, token


def _close_proc_streams(proc: subprocess.Popen[bytes]) -> None:
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


def _run_request_child(payload: bytes, req_deadline: float) -> tuple[bytes, int]:
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", _CLIENT_CHILD_CODE],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={},
        start_new_session=True,
    )
    try:
        remaining = req_deadline - time.monotonic()
        if remaining <= 0:
            _fail_from("fleet request deadline expired", None)
        stdout_bytes, _ = proc.communicate(input=payload, timeout=remaining)
        if time.monotonic() > req_deadline:
            _fail_from("fleet request deadline expired", None)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc, grace_s=0.2)
        _fail_from("fleet request timed out", None)
    except BaseException as exc:
        if proc.poll() is None:
            _kill_process_group(proc, grace_s=0.2)
        if isinstance(exc, OSError):
            _fail_from(f"fleet request failed: {exc.__class__.__name__}", None)
        raise
    finally:
        _close_proc_streams(proc)
    return stdout_bytes, int(proc.returncode or 0)


def _parse_child_response(stdout_bytes: bytes, returncode: int) -> tuple[int, str]:
    if returncode != 0:
        _fail_from("fleet request child failed", None)
    try:
        doc = json.loads(stdout_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _fail_from("fleet request returned invalid response", None)
    if not isinstance(doc, dict):
        _fail_from("fleet request returned invalid response", None)
    if doc.get("error") == "overflow":
        _fail_from(f"fleet response exceeded 1 MiB limit (HTTP {doc.get('status')})", None)
    if doc.get("error"):
        err_type = str(doc.get("type") or "transport")
        _fail_from(f"fleet request failed: {err_type}", None)
    return int(doc["status"]), str(doc["body"])


class RadianceClient:
    """Minimal admin client for the Radiance fleet API."""

    def __init__(
        self,
        root_url: str,
        token: str,
        timeout: int = 30,
        *,
        deadline: float | None = None,
    ) -> None:
        self.root_url = root_url.rstrip("/")
        self._token = token
        self.timeout = _finite_number(timeout, "timeout")
        if self.timeout <= 0:
            _fail_from("timeout must be positive", None)
        self.deadline: float | None = (
            _finite_number(deadline, "deadline") if deadline is not None else None
        )

    def request(
        self, method: str, path: str, timeout: float | None = None,
    ) -> tuple[int, str]:
        base_timeout = _finite_number(
            self.timeout if timeout is None else timeout, "timeout",
        )
        if base_timeout <= 0:
            _fail_from("fleet request timeout must be positive", None)
        req_deadline = time.monotonic() + base_timeout
        if self.deadline is not None:
            req_deadline = min(req_deadline, _finite_number(self.deadline, "deadline"))
        remaining = req_deadline - time.monotonic()
        if remaining <= 0:
            _fail_from("fleet request deadline expired", None)
        payload = json.dumps(
            {
                "method": method,
                "url": self.root_url + path,
                "token": self._token,
                "timeout": remaining,
                "max_bytes": _MAX_RESPONSE_BYTES,
            },
        ).encode("utf-8")
        stdout_bytes, returncode = _run_request_child(payload, req_deadline)
        return _parse_child_response(stdout_bytes, returncode)

    def fleet(self) -> dict[str, Any]:
        code, body = self.request("GET", "/admin/fleet", timeout=30)
        if code != HTTPStatus.OK:
            _fail_from(f"fleet read failed: HTTP {code}", None)
        try:
            doc = json.loads(body, object_pairs_hook=relay.strict_json_object_pairs)
        except (json.JSONDecodeError, ValueError) as exc:
            _fail_from(f"fleet response is not valid JSON: {exc}", exc)
        if not isinstance(doc, dict):
            _fail_from("fleet response is not an object", None)
        return doc


def _fleet_server_version(*docs: dict[str, Any] | None) -> str:
    for doc in docs:
        if isinstance(doc, dict):
            val = doc.get("version")
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _add_model_item(
    out: dict[str, dict[str, Any]],
    raw_id: object,
    info: object,
) -> None:
    if not isinstance(raw_id, str) or not raw_id.strip() or not isinstance(info, dict):
        _fail(f"malformed fleet model entry: {raw_id!r}")
    mid = raw_id.strip()
    if mid in out:
        _fail(f"duplicate fleet model id: {mid!r}")
    out[mid] = info


def model_items(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    models = doc.get("models")
    if models is None:
        return {}
    out: dict[str, dict[str, Any]] = {}
    if isinstance(models, dict):
        for raw_mid, info in models.items():
            _add_model_item(out, raw_mid, info)
        return out
    if isinstance(models, list):
        for item in models:
            if not isinstance(item, dict):
                _fail("malformed fleet model entry: expected object")
            _add_model_item(out, item.get("id"), item)
        return out
    _fail("malformed fleet models payload")


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    models = model_items(doc)
    return {
        "version": doc.get("version"),
        "models": {
            mid: {
                key: info.get(key)
                for key in (
                    "state",
                    "tp",
                    "in_flight",
                    "waiting",
                    "pinned",
                    "cards",
                    "gpus",
                )
                if key in info
            }
            for mid, info in models.items()
        },
        "cards": [
            {
                "card": card.get("card"),
                "free_gb": round(card.get("free_bytes", 0) / 1024**3, 3)
                if card.get("free_bytes") is not None
                else None,
                "queues": card.get("queues"),
            }
            for card in (doc.get("cards") or [])
            if isinstance(card, dict)
        ],
    }


def assert_fleet_idle(
    doc: dict[str, Any],
    *,
    allow_resident: frozenset[str] = frozenset(),
) -> None:
    models = model_items(doc)
    if not models:
        _fail("fleet reports no models")
    busy: list[str] = []
    pinned: list[str] = []
    for mid, info in models.items():
        if mid in allow_resident:
            continue
        active = int(info.get("in_flight") or 0)
        queued = int(info.get("waiting") or 0)
        if active or queued:
            busy.append(f"{mid}(in_flight={active},waiting={queued})")
        if info.get("pinned"):
            pinned.append(mid)
    if busy:
        _fail("fleet is busy: " + ", ".join(busy))
    if pinned:
        _fail("fleet has pinned models: " + ", ".join(pinned))


def check_disk(
    paths: list[Path],
    *,
    min_free_gb: float = DEFAULT_MIN_FREE_GB,
    min_tmp_mb: float = DEFAULT_MIN_TMP_MB,
    require_clean_sandbox: bool = True,
    sandbox_root: Path | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for path in paths:
        target = path if path.exists() else path.parent
        target.mkdir(parents=True, exist_ok=True) if not target.exists() else None
        free = shutil.disk_usage(target).free
        report[str(path)] = round(free / 1024**3, 3)
        if free < min_free_gb * 1024**3:
            _fail(
                f"disk headroom at {path} is {free / 1024**3:.2f} GB, "
                f"below {min_free_gb:.2f} GB",
            )
    tmp_free = shutil.disk_usage(_TMP_ROOT).free
    report[str(_TMP_ROOT)] = round(tmp_free / 1024**3, 3)
    if tmp_free < min_tmp_mb * 1024**2:
        _fail(
            f"{_TMP_ROOT} headroom is {tmp_free / 1024**2:.1f} MB, below {min_tmp_mb:.1f} MB",
        )
    sandbox = sandbox_root if sandbox_root is not None else SANDBOX_ROOT
    if require_clean_sandbox and sandbox.exists():
        leftovers = [path.name for path in sandbox.iterdir()]
        if leftovers:
            _fail("sandbox root is not clean: " + ", ".join(sorted(leftovers)[:10]))
    return report


def wait_for_state(
    client: RadianceClient,
    model: str,
    wanted: set[str],
    timeout_s: float,
) -> dict[str, Any]:
    timeout_val = _finite_number(timeout_s, "timeout_s")
    if timeout_val < 0:
        _fail("wait_for_state timeout must be non-negative")
    deadline = time.monotonic() + timeout_val
    client_deadline = getattr(client, "deadline", None)
    if client_deadline is not None:
        deadline = min(deadline, _finite_number(client_deadline, "client.deadline"))
    last: dict[str, Any] | None = None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        doc = client.fleet()
        info = model_items(doc).get(model)
        if not isinstance(info, dict):
            _fail(f"model {model} disappeared from fleet")
        if info.get("state") in wanted and not int(info.get("in_flight") or 0):
            return doc
        last = info
        sleep_for = min(5.0, deadline - time.monotonic())
        if sleep_for <= 0:
            break
        time.sleep(sleep_for)
    state = (last or {}).get("state")
    _fail(f"timeout waiting for {model} state {sorted(wanted)}; last={state}")


def _validate_model_tp_cards(
    mid: str,
    info: dict[str, Any],
    cards: list[int],
    *,
    stage: str,
) -> None:
    tp = info.get("tp")
    if tp is None:
        return
    if type(tp) is not int or tp <= 0:
        _fail(f"{stage}: model {mid} has invalid tp={tp!r}")
    if (info.get("state") in RESIDENT_STATES or cards) and len(cards) != tp:
        _fail(
            f"{stage}: model {mid} tp={tp} does not match {len(cards)} cards ({cards})",
        )


def _collect_other_models(
    models: dict[str, dict[str, Any]],
    model: str,
    allow_resident: frozenset[str],
) -> tuple[list[str], dict[int, str]]:
    has_tp_schema = relay.has_tp_schema(models)
    other_loaded: list[str] = []
    allowed_cards: dict[int, str] = {}
    for mid, info in models.items():
        if mid == model:
            continue
        cards = model_cards(info)
        state_str = str(info.get("state") or "")
        if mid in allow_resident:
            if state_str not in COLD_STATES | RESIDENT_STATES:
                other_loaded.append(mid)
            else:
                if state_str in RESIDENT_STATES and not cards:
                    _fail(f"allowed resident model {mid} reported no cards")
                _validate_model_tp_cards(mid, info, cards, stage="assert_can_load")
                for cid in cards:
                    if cid in allowed_cards:
                        _fail(
                            f"card overlap on card {cid} between allowed resident "
                            f"{allowed_cards[cid]} and {mid}",
                        )
                    allowed_cards[cid] = mid
            continue
        allowed_states = (
            COLD_STATES | RESIDENT_STATES
            if relay.is_virtual_alias(info, cards, has_tp_schema=has_tp_schema)
            else COLD_STATES
        )
        if state_str not in allowed_states or cards:
            other_loaded.append(mid)
    return other_loaded, allowed_cards


def assert_can_load(
    doc: dict[str, Any],
    model: str,
    *,
    allow_resident: frozenset[str] = frozenset(),
) -> str:
    if model in allow_resident:
        _fail(f"target model {model} cannot also be in allow_resident")
    assert_fleet_idle(doc, allow_resident=allow_resident)
    models = model_items(doc)
    if model not in models:
        _fail(f"target model {model} is not present in fleet")
    other_loaded, allowed_cards = _collect_other_models(models, model, allow_resident)
    if other_loaded:
        _fail(
            "refusing to disturb other resident models: "
            + ", ".join(sorted(other_loaded)),
        )
    target_info = models[model]
    target_cards = model_cards(target_info)
    state = str(target_info.get("state") or "")
    if allowed_cards and state in RESIDENT_STATES and not target_cards:
        _fail(
            f"target model {model} reported no cards while allowed resident models are loaded",
        )
    _validate_model_tp_cards(model, target_info, target_cards, stage="assert_can_load")
    for cid in target_cards:
        if cid in allowed_cards:
            _fail(
                f"card overlap on card {cid} between allowed resident "
                f"{allowed_cards[cid]} and {model}",
            )
    if state in RESIDENT_STATES:
        return "resident"
    if state in {"cold", "failed"}:
        return "cold"
    _fail(f"target model {model} is in unhandled state {state!r}; refusing to act")


def _is_valid_generation(gen: tuple[object, object, object]) -> bool:
    return all(type(v) is int and v >= 0 for v in gen)


def _owns_load_transition(
    before_gen: tuple[object, object, object],
    after_gen: tuple[object, object, object],
) -> bool:
    return (
        _is_valid_generation(before_gen)
        and _is_valid_generation(after_gen)
        and after_gen == (int(before_gen[0]) + 1, before_gen[1], before_gen[2])
    )


def _rollback_post_load(
    client: RadianceClient,
    model: str,
    doc: dict[str, Any],
    before_gen: tuple[object, object, object],
    post_exc: QueueError,
    *,
    timeout_s: int,
    allow_resident: frozenset[str],
) -> None:
    target_after = model_items(doc).get(model) or {}
    after_gen = _model_generation(target_after)
    owns_load = _owns_load_transition(before_gen, after_gen)
    refuse_reason = (
        "target is pinned"
        if target_after.get("pinned")
        else "target is busy"
        if int(target_after.get("in_flight") or 0) or int(target_after.get("waiting") or 0)
        else None
        if owns_load
        else f"ownership generation mismatch {before_gen!r} -> {after_gen!r}"
    )
    if refuse_reason is not None:
        _fail_from(f"{post_exc}; rollback refused: {refuse_reason}", post_exc)
    rollback_timeout = (
        min(timeout_s, DEFAULT_UNLOAD_TIMEOUT_S)
        if timeout_s > 0
        else DEFAULT_UNLOAD_TIMEOUT_S
    )
    try:
        unload_model(
            client,
            model,
            timeout_s=rollback_timeout,
            expected_generation=after_gen,
            allow_resident=allow_resident,
        )
    except (QueueError, relay.RelayError, OSError, TimeoutError) as exc:
        _fail_from(f"{post_exc}; rollback unload {model} failed: {exc}", post_exc)


def load_model(
    client: RadianceClient,
    model: str,
    timeout_s: int = DEFAULT_LOAD_TIMEOUT_S,
    *,
    allow_resident: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], bool]:
    doc = client.fleet()
    state = assert_can_load(doc, model, allow_resident=allow_resident)
    if state == "resident":
        return doc, False
    before_gen = _model_generation(model_items(doc).get(model) or {})
    if not _is_valid_generation(before_gen):
        _fail(
            f"refusing to load {model}: invalid pre-load generation evidence {before_gen!r}",
        )
    code, body = client.request(
        "POST", f"/admin/models/{model}/load", timeout=timeout_s,
    )
    if code not in (HTTPStatus.OK, HTTPStatus.ACCEPTED):
        lowered = body.lower()
        if code == HTTPStatus.SERVICE_UNAVAILABLE and (
            "out of memory" in lowered
            or "insufficient_memory" in lowered
            or "startup failed" in lowered
            or "did not load" in lowered
        ):
            reason = "out of memory" if "memory" in lowered else "startup failed"
            _fail_unavailable(f"load {model} failed: HTTP 503 {reason}")
        detail = "busy/conflict" if code == HTTPStatus.CONFLICT else "rejected"
        _fail(f"load {model} failed: HTTP {code} {detail}")
    doc = wait_for_state(client, model, RESIDENT_STATES, timeout_s)
    try:
        post_state = assert_can_load(doc, model, allow_resident=allow_resident)
        if post_state != "resident":
            _fail(f"load {model} did not reach a resident state")
    except QueueError as post_exc:
        _rollback_post_load(
            client,
            model,
            doc,
            before_gen,
            post_exc,
            timeout_s=timeout_s,
            allow_resident=allow_resident,
        )
        raise
    after_gen = _model_generation(model_items(doc).get(model) or {})
    if not _owns_load_transition(before_gen, after_gen):
        _fail(
            f"load {model} succeeded with unowned or invalid generation "
            f"{before_gen!r} -> {after_gen!r}",
        )
    return doc, True


def _check_unload_generation(
    model: str,
    info: dict[str, Any],
    expected_generation: tuple[Any, Any, Any] | None,
) -> None:
    if expected_generation is None:
        return
    actual_gen = (info.get("loads"), info.get("unloads"), info.get("parks"))
    if not (
        _is_valid_generation(expected_generation)
        and _is_valid_generation(actual_gen)
    ):
        _fail(
            f"refusing to unload {model}: invalid generation evidence "
            f"{expected_generation!r} -> {actual_gen!r}",
        )
    if actual_gen != expected_generation:
        _fail(
            f"refusing to unload {model}: generation changed "
            f"{expected_generation!r} -> {actual_gen!r}",
        )


def unload_model(
    client: RadianceClient,
    model: str,
    timeout_s: int = DEFAULT_UNLOAD_TIMEOUT_S,
    *,
    expected_generation: tuple[Any, Any, Any] | None = None,
    allow_resident: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], bool]:
    if model in allow_resident:
        _fail(f"refusing to unload allowed resident model: {model}")
    doc = client.fleet()
    models = model_items(doc)
    if model not in models:
        _fail(f"target model {model} is not present in fleet")
    info = models[model]
    _check_unload_generation(model, info, expected_generation)
    state = info.get("state")
    if state in {"cold", "failed"}:
        return doc, False
    if int(info.get("in_flight") or 0) or int(info.get("waiting") or 0):
        _fail(f"refusing to unload busy model {model}")
    if info.get("pinned"):
        _fail(f"refusing to unload pinned model {model}")
    code, _body = client.request(
        "POST", f"/admin/models/{model}/unload", timeout=timeout_s,
    )
    if code == HTTPStatus.CONFLICT:
        _fail(f"unload {model} returned 409; refusing to unpin or force unload")
    if code not in (HTTPStatus.OK, HTTPStatus.ACCEPTED, HTTPStatus.NO_CONTENT):
        _fail(f"unload {model} failed: HTTP {code} rejected")
    doc = wait_for_state(client, model, {"cold"}, timeout_s)
    assert_fleet_idle(doc, allow_resident=allow_resident)
    return doc, True


def process_leftovers() -> list[str]:
    result = subprocess.run(
        ["ps", "-eo", "pid,args"], capture_output=True, text=True, check=False,
    )
    hits: list[str] = []
    for line in result.stdout.splitlines():
        if "pi --mode json" in line or "pi-run-" in line:
            if "fleet_queue.py" in line or "grep" in line:
                continue
            hits.append(line.strip())
    return hits


def _validate_pack_model_cards(
    mid: str,
    cards_raw: object,
    tp: int,
    used_cards: dict[int, str],
) -> list[int]:
    if not isinstance(cards_raw, list):
        _fail(f"model {mid} needs a cards list")
    cards: list[int] = []
    for card in cards_raw:
        if not isinstance(card, int) or isinstance(card, bool) or card < 0:
            _fail(f"model {mid} has an invalid card id {card!r}")
        if card in cards:
            _fail(f"model {mid} lists card {card} twice")
        if card in used_cards:
            _fail(
                f"cards must be disjoint: card {card} used by "
                f"{used_cards[card]} and {mid}",
            )
        cards.append(card)
        used_cards[card] = mid
    if len(cards) != tp:
        _fail(f"model {mid} tp={tp} does not match {len(cards)} cards")
    return sorted(cards)


def _validate_pack_model_spec(
    raw: object,
    seen_ids: set[str],
    used_cards: dict[int, str],
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        _fail("batch model entry must be an object")
    mid = str(raw.get("id") or "").strip()
    if not mid:
        _fail("batch model entry needs an id")
    if mid in seen_ids:
        _fail(f"duplicate model id in batch manifest: {mid}")
    seen_ids.add(mid)
    tp = raw.get("tp")
    if isinstance(tp, bool) or not isinstance(tp, int) or tp < 1:
        _fail(f"model {mid} needs a positive integer tp")
    cards = _validate_pack_model_cards(mid, raw.get("cards"), tp, used_cards)
    model_entry: dict[str, Any] = {"id": mid, "tp": tp, "cards": cards}
    if "min_headroom_gb" in raw:
        override = raw.get("min_headroom_gb")
        if (
            isinstance(override, bool)
            or not isinstance(override, (int, float))
            or not math.isfinite(float(override))
            or float(override) <= 0
        ):
            _fail(f"model {mid} min_headroom_gb must be a finite positive number")
        model_entry["min_headroom_gb"] = float(override)
    return model_entry


def validate_batch_manifest(doc: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a packed batch manifest before any load."""
    if not isinstance(doc, dict):
        _fail("batch manifest must be a JSON object")
    if doc.get("version") != 1:
        _fail("batch manifest version must be 1")
    run_id = str(doc.get("run_id") or "").strip()
    if not run_id:
        _fail("batch manifest needs a non-empty run_id")
    host = str(doc.get("host") or "radiance")
    if host != "radiance":
        _fail("packed batch manifest is only valid for radiance")
    execution_mode = str(doc.get("execution_mode") or "packed")
    if execution_mode != "packed":
        _fail("batch manifest execution_mode must be packed")
    models_raw = doc.get("models")
    if not isinstance(models_raw, list) or len(models_raw) < _MIN_PACK_MODELS:
        _fail("packed batch manifest needs at least two models")
    headroom = doc.get("min_headroom_gb", 0.5)
    if (
        isinstance(headroom, bool)
        or not isinstance(headroom, (int, float))
        or not math.isfinite(float(headroom))
        or headroom < 0
    ):
        _fail("min_headroom_gb must be a finite non-negative number")
    seen_ids: set[str] = set()
    used_cards: dict[int, str] = {}
    models = [
        _validate_pack_model_spec(raw, seen_ids, used_cards) for raw in models_raw
    ]
    return {
        "version": 1,
        "run_id": run_id,
        "host": host,
        "execution_mode": execution_mode,
        "min_headroom_gb": float(headroom),
        "models": models,
    }


def load_batch_manifest(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=relay.strict_json_object_pairs,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        _fail_from(f"cannot read batch manifest: {exc}", exc)
    return validate_batch_manifest(doc)


def manifest_fingerprint(manifest: dict[str, Any]) -> str:
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode(
        "utf-8",
    )
    return hashlib.sha256(payload).hexdigest()


def model_cards(info: dict[str, Any]) -> list[int]:
    raw = info.get("cards") if info.get("cards") is not None else info.get("gpus")
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail(f"unreadable card placement value: {raw!r}")
    cards: list[int] = []
    for item in raw:
        if type(item) is int and item >= 0:
            cards.append(item)
        elif isinstance(item, str) and item.isascii() and item.isdigit():
            cards.append(int(item))
        else:
            _fail(f"unreadable card placement value: {item!r}")
    if len(set(cards)) != len(cards):
        _fail(f"duplicate card placement values: {cards!r}")
    return sorted(cards)


def _explicit_card_id(card: dict[str, Any]) -> int | None:
    for key in ("card", "index", "id"):
        if key in card:
            val = card[key]
            if type(val) is int and val >= 0:
                return val
            if isinstance(val, str) and val.isascii() and val.isdigit():
                return int(val)
            return None
    return None


def fleet_card_free_bytes(doc: dict[str, Any]) -> dict[int, int | None]:
    raw_cards = doc.get("cards") if doc.get("cards") is not None else doc.get("gpus")
    if not isinstance(raw_cards, list):
        return {}
    out: dict[int, int | None] = {}
    for card in raw_cards:
        if not isinstance(card, dict):
            return {}
        cid = _explicit_card_id(card)
        if cid is None or cid in out:
            return {}
        free = card.get("free_bytes")
        valid_free = (
            not isinstance(free, bool)
            and isinstance(free, (int, float))
            and math.isfinite(float(free))
            and free >= 0
        )
        out[cid] = int(free) if valid_free else None
    return out


def residency_snapshot(doc: dict[str, Any]) -> dict[str, Any]:
    models: dict[str, dict[str, Any]] = {}
    for mid, info in model_items(doc).items():
        models[mid] = {
            "state": info.get("state"),
            "tp": info.get("tp"),
            "file": info.get("file"),
            "cards": model_cards(info),
            "in_flight": int(info.get("in_flight") or 0),
            "waiting": int(info.get("waiting") or 0),
            "pinned": bool(info.get("pinned")),
            "loads": info.get("loads"),
            "unloads": info.get("unloads"),
            "parks": info.get("parks"),
        }
    return {
        "version": doc.get("version"),
        "models": models,
        "cards_free_bytes": fleet_card_free_bytes(doc),
    }


def _check_allowed_resident_state(
    mid: str,
    info: dict[str, Any],
    external_cards: dict[int, str],
    *,
    stage: str,
) -> None:
    if info.get("state") not in COLD_STATES | RESIDENT_STATES:
        _fail(
            f"{stage}: allowed resident model {mid} is in unhandled state "
            f"{info.get('state')!r}",
        )
    ext_cards = model_cards(info)
    if info.get("state") in RESIDENT_STATES and not ext_cards:
        _fail(f"{stage}: allowed resident model {mid} reported no cards")
    _validate_model_tp_cards(mid, info, ext_cards, stage=stage)
    for cid in ext_cards:
        if cid in external_cards:
            _fail(
                f"{stage}: card overlap on card {cid} between allowed resident "
                f"{external_cards[cid]} and {mid}",
            )
        external_cards[cid] = mid


def _check_pack_fleet_states(
    models: dict[str, dict[str, Any]],
    pack_ids: set[str],
    loaded_ids: set[str],
    allow_resident: frozenset[str],
    *,
    stage: str,
    allow_pack_busy: bool,
) -> dict[int, str]:
    has_tp_schema = relay.has_tp_schema(models)
    external_cards: dict[int, str] = {}
    for mid, info in models.items():
        if mid not in pack_ids and mid in allow_resident:
            _check_allowed_resident_state(mid, info, external_cards, stage=stage)
            continue
        if info.get("pinned"):
            _fail(f"{stage}: fleet has pinned model {mid}")
        busy = int(info.get("in_flight") or 0) + int(info.get("waiting") or 0)
        if mid in pack_ids:
            if busy and not (allow_pack_busy and mid in loaded_ids):
                _fail(f"{stage}: pack model {mid} is busy ({busy})")
            if info.get("state") not in COLD_STATES | RESIDENT_STATES:
                _fail(
                    f"{stage}: pack model {mid} is in unhandled state "
                    f"{info.get('state')!r}",
                )
        else:
            if busy:
                _fail(f"{stage}: external model {mid} is busy ({busy})")
            cards = info.get("cards") or []
            allowed_states = (
                COLD_STATES | RESIDENT_STATES
                if relay.is_virtual_alias(info, cards, has_tp_schema=has_tp_schema)
                else COLD_STATES
            )
            if info.get("state") not in allowed_states or cards:
                _fail(
                    f"{stage}: unexpected resident model {mid} "
                    f"state={info.get('state')!r}",
                )
    return external_cards


def _check_cold_pack_target(
    spec: dict[str, Any],
    info: dict[str, Any],
    *,
    stage: str,
) -> None:
    mid = spec["id"]
    if info.get("state") not in COLD_STATES:
        _fail(
            f"{stage}: expected {mid} cold/failed before load, "
            f"state={info.get('state')!r}",
        )
    if info.get("tp") is not None and (
        type(info["tp"]) is not int or info["tp"] != spec["tp"]
    ):
        _fail(
            f"{stage}: model {mid} fleet tp={info.get('tp')!r} != manifest tp={spec['tp']}",
        )
    pre_cards = model_cards(info)
    _validate_model_tp_cards(mid, info, pre_cards, stage=stage)
    if pre_cards:
        _fail(f"{stage}: cold target {mid} unexpectedly holds cards {pre_cards}")


def _check_pack_model_placements(
    manifest: dict[str, Any],
    models: dict[str, dict[str, Any]],
    loaded_ids: set[str],
    free_by_card: dict[int, int | None],
    external_cards: dict[int, str],
    *,
    stage: str,
) -> None:
    used_cards: dict[int, str] = {}
    for spec in manifest["models"]:
        mid = spec["id"]
        for cid in spec["cards"]:
            if cid in external_cards:
                _fail(
                    f"{stage}: card overlap on card {cid} between allowed resident "
                    f"{external_cards[cid]} and {mid}",
                )
        info = models.get(mid)
        if not info:
            _fail(f"{stage}: target model {mid} is not present in fleet")
        if mid not in loaded_ids:
            _check_cold_pack_target(spec, info, stage=stage)
            continue
        _check_loaded_pack_model(
            spec,
            info,
            manifest["min_headroom_gb"],
            free_by_card,
            external_cards,
            used_cards,
            stage=stage,
        )


def _check_loaded_pack_model(
    spec: dict[str, Any],
    info: dict[str, Any],
    default_headroom_gb: float,
    free_by_card: dict[int, int | None],
    external_cards: dict[int, str],
    used_cards: dict[int, str],
    *,
    stage: str,
) -> None:
    mid = spec["id"]
    if info.get("state") not in RESIDENT_STATES:
        _fail(
            f"{stage}: loaded model {mid} is not resident "
            f"(state={info.get('state')!r})",
        )
    actual_cards = model_cards(info)
    _validate_model_tp_cards(mid, info, actual_cards, stage=stage)
    if external_cards and not actual_cards:
        _fail(
            f"{stage}: loaded model {mid} reported no cards while allowed resident models are loaded",
        )
    if actual_cards != spec["cards"]:
        _fail(f"{stage}: {mid} actual cards {actual_cards} != requested {spec['cards']}")
    model_headroom_gb = float(spec.get("min_headroom_gb", default_headroom_gb))
    min_headroom_bytes = int(model_headroom_gb * 1024**3)
    for cid in actual_cards:
        if cid in external_cards:
            _fail(
                f"{stage}: card overlap on card {cid} between allowed resident "
                f"{external_cards[cid]} and {mid}",
            )
        if cid in used_cards:
            _fail(f"{stage}: card overlap on card {cid} between {used_cards[cid]} and {mid}")
        used_cards[cid] = mid
        free = free_by_card.get(cid)
        if free is None:
            _fail(f"{stage}: fleet did not report free memory for card {cid}")
        if free < min_headroom_bytes:
            _fail(
                f"{stage}: card {cid} headroom {free / 1024**3:.3f} GB "
                f"below {model_headroom_gb:.3f} GB for {mid}",
            )


def _check_pack_baseline_stability(
    baseline: dict[str, Any],
    models: dict[str, dict[str, Any]],
    loaded_ids: set[str],
    *,
    stage: str,
) -> None:
    base_models = baseline.get("models") or {}
    for mid in loaded_ids:
        before = base_models.get(mid) or {}
        after = models.get(mid) or {}
        for key in ("state", "cards", "loads", "unloads", "parks"):
            if before.get(key) != after.get(key):
                _fail(
                    f"{stage}: residency changed for {mid} ({key}: "
                    f"{before.get(key)!r} -> {after.get(key)!r})",
                )
    base_has_tp = relay.has_tp_schema(base_models)
    cur_has_tp = relay.has_tp_schema(models)
    base_resident = {
        mid
        for mid, info in base_models.items()
        if info.get("state") in RESIDENT_STATES
        and not relay.is_virtual_alias(info, info.get("cards") or [], has_tp_schema=base_has_tp)
    }
    current_resident = {
        mid
        for mid, info in models.items()
        if info.get("state") in RESIDENT_STATES
        and not relay.is_virtual_alias(info, info.get("cards") or [], has_tp_schema=cur_has_tp)
    }
    if base_resident != current_resident:
        _fail(
            f"{stage}: resident model set changed: "
            f"{sorted(base_resident)} -> {sorted(current_resident)}",
        )


def _assert_pack_residency(
    doc: dict[str, Any],
    manifest: dict[str, Any],
    loaded_ids: set[str],
    *,
    stage: str,
    baseline: dict[str, Any] | None = None,
    allow_pack_busy: bool = False,
    allow_resident: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Fail closed unless actual residency matches the manifest exactly."""
    snap = residency_snapshot(doc)
    models = snap["models"]
    pack_ids = {spec["id"] for spec in manifest["models"]}
    if overlap := pack_ids & allow_resident:
        _fail(f"{stage}: allow_resident overlaps pack models: {', '.join(sorted(overlap))}")
    external_cards = _check_pack_fleet_states(
        models,
        pack_ids,
        loaded_ids,
        allow_resident,
        stage=stage,
        allow_pack_busy=allow_pack_busy,
    )
    _check_pack_model_placements(
        manifest,
        models,
        loaded_ids,
        snap["cards_free_bytes"],
        external_cards,
        stage=stage,
    )
    if baseline is not None:
        _check_pack_baseline_stability(baseline, models, loaded_ids, stage=stage)
    return snap


def atomic_write(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _kill_process_group(
    process: subprocess.Popen[Any], grace_s: float = 10.0,
) -> None:
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=max(0.1, grace_s))
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def run_command(
    argv: list[str],
    env: dict[str, str],
    *,
    timeout_s: float,
    stop_event: threading.Event | None = None,
) -> int:
    timeout_val = _finite_number(timeout_s, "timeout_s")
    if timeout_val <= 0:
        _fail("command timeout must be positive")
    process = subprocess.Popen(
        argv,
        cwd=REPO_ROOT,
        env=env,
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout_val
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_process_group(process)
            _fail(f"command exceeded {timeout_s}s timeout")
        try:
            return process.wait(timeout=min(0.5, remaining))
        except subprocess.TimeoutExpired:
            if stop_event is not None and stop_event.is_set():
                _kill_process_group(process)
                _fail_from("command cancelled after sibling suite failure", None)
            if time.monotonic() >= deadline:
                _kill_process_group(process)
                _fail_from(f"command exceeded {timeout_s}s timeout", None)


def _with_packed_long_context_flag(
    commands: list[tuple[str, list[str]]],
) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for suite, argv in commands:
        is_long_ctx = any(str(tok).endswith("long_context.py") for tok in argv)
        if is_long_ctx and "--allow-disjoint-siblings" not in argv:
            out.append((suite, [*argv, "--allow-disjoint-siblings"]))
        else:
            out.append((suite, argv))
    return out


def build_commands(
    *,
    matrix_config: Path,
    bank: str,
    suites: set[str] | None,
    model: str,
    out_dir: Path,
    base_url: str,
    real_config: Path | None,
    role_config: Path | None,
    flow_config: Path | None,
    parallel: int,
    execution_mode: str = "solo",
    host: HostName = "radiance",
) -> list[tuple[str, list[str]]]:
    config = _load_matrix_config(matrix_config)
    args = SimpleNamespace(
        iter_timeout=None,
        task_timeout=None,
        out_dir=out_dir,
        parallel=parallel,
        role_config=role_config,
        real_config=real_config,
        flow_config=flow_config,
        api_key_file=None,
        cloud_model=None,
        cloud_base_url=None,
        cloud_api_key_file=None,
        host=host,
        base_url=base_url,
        model=model,
        model_key=model,
        execution_mode=execution_mode,
    )
    commands = matrix.build_commands(config, bank, suites, args)
    return _with_packed_long_context_flag(commands) if execution_mode == "packed" else commands


def _rewrite_base_url(commands: list[tuple[str, list[str]]], base_url: str) -> list[tuple[str, list[str]]]:
    return [(s, [base_url if i > 0 and a[i - 1] == "--base-url" else v for i, v in enumerate(a)]) for s, a in commands]
def _http_get_models(url: str, headers: dict[str, str], timeout_s: float) -> tuple[int, bytes]:
    parsed = urllib.parse.urlsplit(url)
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    with contextlib.closing(conn_cls(parsed.hostname or "", parsed.port, timeout=timeout_s)) as conn:
        conn.request("GET", parsed.path or "/", headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read(_MAX_RESPONSE_BYTES + 1)


def verify_solo_endpoint(
    base_url: str,
    model: str,
    api_key: str = "",
    *,
    timeout_s: float = 15.0,
    opener: _Opener | None = None,
) -> None:
    """Preflight GET /v1/models on a solo host and fail closed unless model is advertised."""
    try:
        url = relay.upstream_root(base_url) + "/v1/models"
        headers = {"Authorization": f"Bearer {api_key}", "X-Api-Key": api_key} if api_key else {}
        if opener is not None:
            with opener.open(url, timeout=timeout_s) as resp:
                status, raw = resp.status, resp.read(_MAX_RESPONSE_BYTES + 1)
        else:
            status, raw = _http_get_models(url, headers, timeout_s)
        if status != HTTPStatus.OK or len(raw) > _MAX_RESPONSE_BYTES:
            _fail(f"solo endpoint preflight invalid (HTTP {status})")
        doc = json.loads(raw.decode("utf-8"))
    except (relay.RelayError, OSError, urllib.error.URLError, http.client.HTTPException, UnicodeDecodeError, json.JSONDecodeError) as exc:
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()
        _fail_from(f"solo endpoint preflight failed: {exc.__class__.__name__}", None)
    raw_items = (doc.get("data") if "data" in doc else doc.get("models")) if isinstance(doc, dict) else None
    ids = ({str(k) for k, v in raw_items.items() if isinstance(v, dict)} if isinstance(raw_items, dict) else {str(i.get("id")) for i in raw_items if isinstance(i, dict) and i.get("id")}) if isinstance(raw_items, (list, dict)) else None
    if ids is None or model not in ids:
        _fail(f"solo endpoint missing model {model!r} in /v1/models")


def _resume_check(
    model: str,
    entry: dict[str, Any],
    commands: list[tuple[str, list[str]]],
) -> None:
    """Recheck current completed commands and a completed model's coverage."""
    recorded = entry.get("commands")
    if not isinstance(recorded, dict):
        if entry.get("completed"):
            _fail(f"{model} marked completed without command records")
        return
    complete = True
    for index, (suite, argv) in enumerate(commands):
        key = f"{index:02d}:{suite}"
        record = recorded.get(key)
        if not isinstance(record, dict) or record.get("state") != "completed":
            complete = False
            continue
        validation = validate_results.validate_command_results(suite, argv)
        if not validation.get("ok"):
            errors = "; ".join(validation.get("errors") or [])
            _fail(f"{model} {key} completed record rejected: {errors}")
        record["validation"] = validation
    if entry.get("completed") and not complete:
        _fail(f"{model} marked completed with missing command records")


def _check_solo_command_preconditions(
    client: RadianceClient | None,
    model: str,
    key: str,
    *,
    out_dir: Path,
    scratch_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
) -> None:
    if process_leftovers():
        _fail("leftover pi process found before command")
    check_disk(
        [out_dir, scratch_root],
        min_free_gb=min_free_gb,
        min_tmp_mb=min_tmp_mb,
    )
    info = (model_items(client.fleet()).get(model) or {}) if client is not None else {"state": "ready"}
    if info.get("state") not in RESIDENT_STATES:
        _fail(f"target {model} is no longer resident before {key}")
    if int(info.get("in_flight") or 0) or int(info.get("waiting") or 0):
        _fail(f"target {model} is busy before {key}")


def _check_solo_command_postconditions() -> None:
    leftovers = process_leftovers()
    if leftovers:
        _fail("leftover processes after command: " + "; ".join(leftovers[:3]))
    if SANDBOX_ROOT.exists():
        leftovers_dirs = sorted(path.name for path in SANDBOX_ROOT.iterdir())
        if leftovers_dirs:
            _fail("leftover sandbox directories: " + ", ".join(leftovers_dirs[:5]))


def _run_solo_model_commands(
    client: RadianceClient | None,
    model: str,
    entry: dict[str, Any],
    commands: list[tuple[str, list[str]]],
    env: dict[str, str],
    *,
    out_dir: Path,
    scratch_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
) -> None:
    for index, (suite, argv) in enumerate(commands):
        key = f"{index:02d}:{suite}"
        prior = entry["commands"].get(key)
        if prior and prior.get("state") == "completed":
            print(f"[queue] skip completed {model} {key}", flush=True)
            continue
        _check_solo_command_preconditions(
            client,
            model,
            key,
            out_dir=out_dir,
            scratch_root=scratch_root,
            min_free_gb=min_free_gb,
            min_tmp_mb=min_tmp_mb,
        )
        print(f"[queue] {model} run {key}: {' '.join(argv[:4])} ...", flush=True)
        timeout = int((command_timeouts or {}).get(suite, command_timeout_s))
        if timeout <= 0:
            _fail(f"no positive command watchdog for suite {suite}")
        rc = run_command(argv, env, timeout_s=timeout)
        _check_solo_command_postconditions()
        validation = (
            validate_results.validate_command_results(suite, argv) if rc == 0 else None
        )
        validation_ok = validation is not None and bool(validation["ok"])
        entry["commands"][key] = {
            "suite": suite,
            "argv": argv,
            "returncode": rc,
            "state": "completed" if rc == 0 and validation_ok else "failed",
            "finished_utc": utc_now(),
            "validation": validation,
        }
        if validation is not None and not validation_ok:
            entry["commands"][key]["failure"] = (
                "result validation failed: " + "; ".join(validation.get("errors") or [])
            )
        atomic_write(checkpoint_path, checkpoint)
        if rc != 0:
            _fail(f"command {key} failed with exit {rc}")
        if not validation_ok:
            _fail(
                f"command {key} result validation failed: "
                + "; ".join((validation or {}).get("errors") or []),
            )


def _cleanup_solo_model(
    client: RadianceClient | None,
    model: str,
    entry: dict[str, Any],
    *,
    loaded_here: bool,
    expected_generation: tuple[Any, Any, Any] | None = None,
    scoped: relay.ScopedRelay | None,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
    allow_resident: frozenset[str],
    loaded_models: list[str],
) -> None:
    if scoped is not None:
        scoped.close()
    try:
        if loaded_here and client is not None:
            if expected_generation is None or not _is_valid_generation(expected_generation):
                _fail(
                    f"refusing to unload {model}: missing or invalid generation evidence "
                    f"{expected_generation!r}",
                )
            unload_doc, _ = unload_model(
                client,
                model,
                expected_generation=expected_generation,
                allow_resident=allow_resident,
            )
            entry["fleet_after"] = summary(unload_doc)
        elif client is not None:
            entry["fleet_after"] = summary(client.fleet())
        entry["unloaded_by_queue"] = loaded_here
        atomic_write(checkpoint_path, checkpoint)
        if model in loaded_models:
            loaded_models.remove(model)
    except Exception as cleanup_exc:
        entry["cleanup_error"] = f"{cleanup_exc.__class__.__name__}: {cleanup_exc}"
        atomic_write(checkpoint_path, checkpoint)
        print(f"[queue] CLEANUP FAILED for {model}: {cleanup_exc}", flush=True)
        raise


def _build_solo_env(
    env_base: dict[str, str],
    model: str,
    scratch_root: Path,
    *,
    has_client: bool,
    host: HostName,
    run_id: str,
    server_version: str,
) -> dict[str, str]:
    model_scratch = scratch_root / model
    model_scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(env_base)
    if has_client:
        env["BENCH_FLEET_GUARD"] = "radiance"
    else:
        env.pop("BENCH_FLEET_GUARD", None)
    env["BENCH_REAL_ISSUES_SCRATCH"] = str(model_scratch)
    env["BENCH_EXECUTION_MODE"] = "solo"
    env["BENCH_HOST"] = host
    env["BENCH_RUN_ID"] = run_id
    if server_version and not str(env.get("BENCH_SERVER_VERSION") or "").strip():
        env["BENCH_SERVER_VERSION"] = server_version
    return env


def _solo_loaded_generation(
    client: RadianceClient | None,
    model: str,
    after_doc: dict[str, Any],
) -> tuple[object, object, object] | None:
    if client is None:
        return None
    after_gen = _model_generation(model_items(after_doc).get(model) or {})
    if not _is_valid_generation(after_gen):
        _fail(
            f"after load {model}: missing or invalid generation evidence {after_gen!r}",
        )
    return after_gen


def _run_solo_model(
    client: RadianceClient | None,
    model: str,
    entry: dict[str, Any],
    commands: list[tuple[str, list[str]]],
    *,
    out_dir: Path,
    scratch_root: Path,
    env_base: dict[str, str],
    min_free_gb: float,
    min_tmp_mb: float,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
    continue_on_load_failure: bool,
    relay_factory: RelayFactory | None,
    host: HostName,
    solo_base_url: str | None,
    solo_api_key: str,
    allow_resident: frozenset[str],
    loaded_models: list[str],
) -> int:
    if client is None:
        verify_solo_endpoint(solo_base_url or "", model, solo_api_key)
    before_doc = client.fleet() if client is not None else {"models": {}, "cards": []}
    print(
        f"[queue] {model} fleet before: {json.dumps(summary(before_doc), sort_keys=True)}",
        flush=True,
    )
    if client is not None:
        assert_fleet_idle(before_doc, allow_resident=allow_resident)
    entry["fleet_before"] = summary(before_doc)
    entry["started_utc"] = utc_now()
    loaded_here, scoped = False, None
    loaded_gen: tuple[object, object, object] | None = None
    try:
        entry["disk_before"] = check_disk(
            [out_dir, scratch_root],
            min_free_gb=min_free_gb,
            min_tmp_mb=min_tmp_mb,
        )
        atomic_write(checkpoint_path, checkpoint)
        try:
            after_doc, loaded_here = (
                load_model(client, model, allow_resident=allow_resident)
                if client is not None
                else ({}, False)
            )
        except ModelUnavailable as exc:
            entry["load_error"] = str(exc)
            entry["load_unavailable"] = True
            entry["finished_utc"] = utc_now()
            if client is not None:
                current_doc = client.fleet()
                assert_fleet_idle(current_doc, allow_resident=allow_resident)
                entry["fleet_after"] = summary(current_doc)
            atomic_write(checkpoint_path, checkpoint)
            if continue_on_load_failure:
                print(f"[queue] {model} unavailable: {exc}; continuing", flush=True)
                return 1
            raise
        if loaded_here:
            loaded_models.append(model)
            loaded_gen = _solo_loaded_generation(client, model, after_doc)
        entry["loaded_by_queue"] = loaded_here
        entry["fleet_loaded"] = summary(after_doc)
        atomic_write(checkpoint_path, checkpoint)
        env = _build_solo_env(
            env_base,
            model,
            scratch_root,
            has_client=client is not None,
            host=host,
            run_id=str(checkpoint.get("run_id") or out_dir.name),
            server_version=_fleet_server_version(before_doc, after_doc),
        )
        if relay_factory is not None:
            scoped = relay_factory(model)
            commands, env["PI_API_KEY"] = (
                _rewrite_base_url(commands, scoped.base_url),
                scoped.config.worker_token,
            )
        _run_solo_model_commands(
            client,
            model,
            entry,
            commands,
            env,
            out_dir=out_dir,
            scratch_root=scratch_root,
            min_free_gb=min_free_gb,
            min_tmp_mb=min_tmp_mb,
            command_timeout_s=command_timeout_s,
            command_timeouts=command_timeouts,
            checkpoint_path=checkpoint_path,
            checkpoint=checkpoint,
        )
        entry["completed"] = True
        entry["finished_utc"] = utc_now()
        atomic_write(checkpoint_path, checkpoint)
    except Exception as exc:
        entry["failure"] = f"{exc.__class__.__name__}: {exc}"
        entry["finished_utc"] = utc_now()
        atomic_write(checkpoint_path, checkpoint)
        raise
    finally:
        _cleanup_solo_model(
            client,
            model,
            entry,
            loaded_here=loaded_here,
            expected_generation=loaded_gen,
            scoped=scoped,
            checkpoint_path=checkpoint_path,
            checkpoint=checkpoint,
            allow_resident=allow_resident,
            loaded_models=loaded_models,
        )
    return 0


def queue(
    *,
    client: RadianceClient | None,
    models: list[str],
    out_dir: Path,
    commands_for_model: CommandsForModel,
    checkpoint_path: Path,
    env_base: dict[str, str],
    scratch_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None = None,
    restore_model: str | None = None,
    continue_on_load_failure: bool = True,
    relay_factory: RelayFactory | None = None, host: HostName = "radiance", solo_base_url: str | None = None, solo_api_key: str = "",
    allow_resident: frozenset[str] = frozenset(),
) -> int:
    if overlap := allow_resident & set(models):
        _fail("allow_resident models overlap target models: " + ", ".join(sorted(overlap)))
    checkpoint = (
        json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint_path.is_file()
        else {"version": 1, "out_dir": str(out_dir), "models": {}}
    )
    checkpoint.setdefault("models", {})
    exit_code = 0
    loaded_models: list[str] = []
    try:
        for model in models:
            entry = checkpoint["models"].setdefault(model, {"commands": {}})
            commands = commands_for_model(model, out_dir / model)
            if not commands:
                _fail(f"no commands selected for model {model}")
            # Resume uses the requested commands, never the saved argv.
            _resume_check(model=model, entry=entry, commands=commands)
            if entry.get("completed"):
                print(f"[queue] skip completed model {model}", flush=True)
                continue
            model_rc = _run_solo_model(
                client,
                model,
                entry,
                commands,
                out_dir=out_dir,
                scratch_root=scratch_root,
                env_base=env_base,
                min_free_gb=min_free_gb,
                min_tmp_mb=min_tmp_mb,
                command_timeout_s=command_timeout_s,
                command_timeouts=command_timeouts,
                checkpoint_path=checkpoint_path,
                checkpoint=checkpoint,
                continue_on_load_failure=continue_on_load_failure,
                relay_factory=relay_factory,
                host=host,
                solo_base_url=solo_base_url,
                solo_api_key=solo_api_key,
                allow_resident=allow_resident,
                loaded_models=loaded_models,
            )
            exit_code = max(exit_code, model_rc)
        if restore_model and client is not None:
            disk = check_disk(
                [out_dir, scratch_root],
                min_free_gb=min_free_gb,
                min_tmp_mb=min_tmp_mb,
            )
            doc, loaded = load_model(client, restore_model, allow_resident=allow_resident)
            checkpoint["restore"] = {
                "model": restore_model,
                "loaded": loaded,
                "disk": disk,
                "fleet": summary(doc),
            }
            atomic_write(checkpoint_path, checkpoint)
        final_doc = client.fleet() if client is not None else {"models": {}, "cards": []}
        if client is not None:
            assert_fleet_idle(final_doc, allow_resident=allow_resident)
        checkpoint["finished_utc"] = utc_now()
        checkpoint["fleet_final"] = summary(final_doc)
        atomic_write(checkpoint_path, checkpoint)
        print(
            f"[queue] complete; fleet: {json.dumps(summary(final_doc), sort_keys=True)}",
            flush=True,
        )
        return exit_code
    finally:
        if loaded_models:
            print(
                f"[queue] models still loaded after exit: {loaded_models}",
                flush=True,
            )


def _load_pack_checkpoint(
    checkpoint_path: Path, manifest: dict[str, Any], fingerprint: str,
) -> dict[str, Any]:
    if checkpoint_path.is_file():
        try:
            doc = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _fail_from(f"cannot read batch checkpoint: {exc}", exc)
        if (
            doc.get("version") != _CHECKPOINT_VERSION_PACKED
            or doc.get("run_id") != manifest["run_id"]
            or doc.get("manifest_sha256") != fingerprint
        ):
            _fail(
                "batch checkpoint does not match manifest/run_id; refusing to mix runs",
            )
        if (
            doc.get("load_pending")
            or doc.get("ambiguous_ownership")
            or doc.get("owned_models")
            or doc.get("cleanup_errors")
            or doc.get("rollback_failure")
            or doc.get("rollback_cleanup_errors")
        ):
            _fail(
                "batch checkpoint has unresolved ownership or cleanup state; refusing unsafe resume",
            )
        models_doc = doc.setdefault("models", {})
        if isinstance(models_doc, dict):
            for mid, entry in models_doc.items():
                if not isinstance(entry, dict):
                    continue
                if (
                    entry.get("load_pending")
                    or entry.get("ambiguous_ownership")
                    or entry.get("cleanup_error")
                    or entry.get("residency_failure")
                ):
                    _fail(
                        f"batch checkpoint has unresolved state for {mid}; refusing unsafe resume",
                    )
        return doc
    return {
        "version": _CHECKPOINT_VERSION_PACKED,
        "run_id": manifest["run_id"],
        "execution_mode": manifest["execution_mode"],
        "host": manifest["host"],
        "manifest": manifest,
        "manifest_sha256": fingerprint,
        "models": {},
        "owned_models": [],
        "started_utc": utc_now(),
    }


def _wait_pack_idle(
    client: RadianceClient,
    _manifest: dict[str, Any],
    loaded_ids: set[str],
    timeout_s: float,
) -> None:
    timeout_val = _finite_number(timeout_s, "timeout_s")
    if timeout_val < 0:
        _fail("drain timeout must be non-negative")
    deadline = time.monotonic() + timeout_val
    client_deadline = getattr(client, "deadline", None)
    if client_deadline is not None:
        deadline = min(deadline, _finite_number(client_deadline, "client.deadline"))
    while True:
        doc = client.fleet()
        info = {mid: model_items(doc).get(mid) or {} for mid in loaded_ids}
        busy = [
            mid
            for mid, item in info.items()
            if int(item.get("in_flight") or 0) or int(item.get("waiting") or 0)
        ]
        if not busy:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _fail(
                "packed models did not drain before unload: " + ", ".join(sorted(busy)),
            )
        time.sleep(min(2.0, remaining))


def packed_queue(
    *,
    client: RadianceClient,
    manifest: dict[str, Any],
    out_dir: Path,
    commands_for_model: CommandsForModel,
    checkpoint_path: Path,
    env_base: dict[str, str],
    scratch_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None = None,
    load_timeout_s: int = DEFAULT_LOAD_TIMEOUT_S,
    unload_timeout_s: int = DEFAULT_UNLOAD_TIMEOUT_S,
    drain_timeout_s: int = 120,
    deadline: float | None = None,
    restore_reserve_s: float = 0.0,
    relay_factory: RelayFactory | None = None,
    allow_resident: frozenset[str] = frozenset(),
) -> int:
    """Run a packed Radiance batch transaction with ownership and rollback."""
    reserve_val = _finite_number(restore_reserve_s, "restore_reserve_s")
    if reserve_val < 0:
        _fail("restore_reserve_s must be a finite non-negative number")
    if deadline is None and reserve_val > 0:
        _fail("restore_reserve_s requires a deadline")
    has_client_deadline = hasattr(client, "deadline")
    prev_client_deadline = getattr(client, "deadline", None)
    prior_deadline = (
        _finite_number(prev_client_deadline, "client.deadline")
        if prev_client_deadline is not None
        else None
    )
    queue_deadline = _finite_number(deadline, "deadline") if deadline is not None else None
    work_cutoff = (
        queue_deadline - reserve_val if queue_deadline is not None else None
    )
    if prior_deadline is not None:
        queue_deadline = (
            min(queue_deadline, prior_deadline)
            if queue_deadline is not None
            else prior_deadline
        )
        work_cutoff = (
            min(work_cutoff, prior_deadline)
            if work_cutoff is not None
            else prior_deadline
        )

    def _set_client_deadline(value: float | None) -> None:
        if has_client_deadline:
            client.deadline = value

    try:
        return _run_packed_queue(
            client=client,
            manifest=manifest,
            out_dir=out_dir,
            commands_for_model=commands_for_model,
            checkpoint_path=checkpoint_path,
            env_base=env_base,
            scratch_root=scratch_root,
            min_free_gb=min_free_gb,
            min_tmp_mb=min_tmp_mb,
            command_timeout_s=command_timeout_s,
            command_timeouts=command_timeouts,
            load_timeout_s=load_timeout_s,
            unload_timeout_s=unload_timeout_s,
            drain_timeout_s=drain_timeout_s,
            work_cutoff=work_cutoff,
            queue_deadline=queue_deadline,
            set_client_deadline=_set_client_deadline,
            relay_factory=relay_factory,
            allow_resident=allow_resident,
        )
    finally:
        _set_client_deadline(prev_client_deadline)


def _remove_empty_run_sandbox(run_sandbox_root: Path) -> str | None:
    try:
        run_sandbox_root.rmdir()
    except FileNotFoundError:
        pass
    except OSError as exc:
        return f"failed to remove run sandbox {run_sandbox_root}: {exc}"
    with contextlib.suppress(OSError):
        run_sandbox_root.parent.rmdir()
    return None


_PACKED_RECOVERABLE = (
    QueueError,
    relay.RelayError,
    OSError,
    RuntimeError,
    ValueError,
    TimeoutError,
)


def _model_generation(info: dict[str, Any]) -> tuple[Any, Any, Any]:
    return (info.get("loads"), info.get("unloads"), info.get("parks"))


def _prepare_pack_commands(
    manifest: dict[str, Any],
    checkpoint: dict[str, Any],
    out_dir: Path,
    commands_for_model: CommandsForModel,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None,
) -> tuple[
    dict[str, list[tuple[str, list[str]]]],
    dict[str, list[int]],
    list[dict[str, Any]],
]:
    commands_by_model: dict[str, list[tuple[str, list[str]]]] = {}
    timeouts_by_model: dict[str, list[int]] = {}
    for spec in manifest["models"]:
        mid = spec["id"]
        checkpoint["models"].setdefault(mid, {"commands": {}})
        commands = _with_packed_long_context_flag(commands_for_model(mid, out_dir / mid))
        if not commands:
            _fail(f"no commands selected for model {mid}")
        resolved_timeouts: list[int] = []
        for suite, _argv in commands:
            timeout = int((command_timeouts or {}).get(suite, command_timeout_s))
            if timeout <= 0:
                _fail(f"no positive command watchdog for {mid} suite {suite}")
            resolved_timeouts.append(timeout)
        commands_by_model[mid] = commands
        timeouts_by_model[mid] = resolved_timeouts
    for spec in manifest["models"]:
        mid = spec["id"]
        _resume_check(model=mid, entry=checkpoint["models"][mid], commands=commands_by_model[mid])
    pending_specs = [
        spec
        for spec in manifest["models"]
        if not checkpoint["models"].get(spec["id"], {}).get("completed")
    ]
    return commands_by_model, timeouts_by_model, pending_specs


def _finalize_already_completed_pack(
    client: RadianceClient,
    manifest: dict[str, Any],
    checkpoint: dict[str, Any],
    commands_by_model: dict[str, list[tuple[str, list[str]]]],
    *,
    checkpoint_path: Path,
    lock: threading.Lock,
    save: Callable[[], None],
    allow_resident: frozenset[str],
) -> int:
    for spec in manifest["models"]:
        mid = spec["id"]
        entry = checkpoint["models"][mid]
        for index, (suite, argv) in enumerate(commands_by_model[mid]):
            key = f"{index:02d}:{suite}"
            record = entry["commands"].get(key)
            if not record or record.get("state") != "completed":
                _fail(f"{mid} marked completed but {key} is not completed")
            validation = validate_results.validate_command_results(suite, argv)
            with lock:
                record["validation"] = validation
                atomic_write(checkpoint_path, checkpoint)
            if not validation["ok"]:
                _fail(
                    f"{mid} {key} result validation failed: "
                    + "; ".join(validation.get("errors") or []),
                )
    final_doc = client.fleet()
    assert_fleet_idle(final_doc, allow_resident=allow_resident)
    _assert_pack_residency(
        final_doc,
        manifest,
        set(),
        stage="completed batch",
        allow_resident=allow_resident,
    )
    checkpoint["finished_utc"] = utc_now()
    checkpoint["fleet_final"] = residency_snapshot(final_doc)
    save()
    print("[packed] all models already completed", flush=True)
    return 0


def _record_uncertain_pack_load(
    client: RadianceClient,
    mid: str,
    entry: dict[str, Any],
    checkpoint: dict[str, Any],
    exc: QueueError,
    save: Callable[[], None],
) -> NoReturn:
    entry["load_pending"] = False
    checkpoint.pop("load_pending", None)
    entry["ambiguous_ownership"] = True
    ambiguous = checkpoint.setdefault("ambiguous_ownership", [])
    if mid not in ambiguous:
        ambiguous.append(mid)
    try:
        entry["fleet_after_uncertain_load"] = residency_snapshot(client.fleet())
    except QueueError:
        entry["fleet_after_uncertain_load"] = None
    save()
    _fail_from(f"packed load {mid} outcome uncertain: {exc}", None)


def _check_pack_load_http(code: int, body: str, mid: str, save: Callable[[], None]) -> None:
    if code in (HTTPStatus.OK, HTTPStatus.ACCEPTED):
        return
    save()
    lowered = body.lower()
    if code == HTTPStatus.SERVICE_UNAVAILABLE and (
        "out of memory" in lowered
        or "insufficient_memory" in lowered
        or "startup failed" in lowered
        or "did not load" in lowered
    ):
        reason = "out of memory" if "memory" in lowered else "startup failed"
        _fail_unavailable(f"packed load {mid} failed: HTTP 503 {reason}")
    detail = "busy/conflict" if code == HTTPStatus.CONFLICT else "rejected"
    _fail(f"packed load {mid} failed: HTTP {code} {detail}")


def _verify_pack_loaded_generation(
    mid: str,
    before_gen: tuple[object, object, object],
    loaded_doc: dict[str, Any],
    entry: dict[str, Any],
    save: Callable[[], None],
) -> tuple[object, object, object]:
    after_gen = _model_generation(model_items(loaded_doc).get(mid) or {})
    if not _is_valid_generation(after_gen):
        entry["residency_failure"] = "missing generation evidence"
        save()
        _fail(f"after load {mid}: missing generation evidence")
    if not _owns_load_transition(before_gen, after_gen):
        reason = f"ownership generation mismatch {before_gen!r} -> {after_gen!r}"
        entry["residency_failure"] = reason
        save()
        _fail(f"after load {mid}: {reason}")
    return after_gen


def _load_pack_spec(
    client: RadianceClient,
    manifest: dict[str, Any],
    spec: dict[str, Any],
    checkpoint: dict[str, Any],
    loaded_here: list[str],
    loaded_generations: dict[str, tuple[Any, Any, Any]],
    *,
    work_cutoff: float | None,
    load_timeout_s: int,
    save: Callable[[], None],
    allow_resident: frozenset[str],
) -> None:
    mid = spec["id"]
    if work_cutoff is not None and time.monotonic() >= work_cutoff:
        _fail(f"packed load {mid} work deadline expired")
    current_doc = client.fleet()
    _assert_pack_residency(
        current_doc,
        manifest,
        set(loaded_here),
        stage=f"before load {mid}",
        allow_resident=allow_resident,
    )
    info = model_items(current_doc).get(mid) or {}
    before_gen = _model_generation(info)
    if not _is_valid_generation(before_gen):
        _fail(
            f"refusing to load {mid}: invalid pre-load generation evidence {before_gen!r}",
        )
    if info.get("tp") is not None and (
        type(info["tp"]) is not int or info["tp"] != spec["tp"]
    ):
        _fail(f"model {mid} fleet tp={info.get('tp')!r} != manifest tp={spec['tp']}")
    entry = checkpoint["models"].setdefault(mid, {"commands": {}})
    entry["load_pending"] = True
    checkpoint["load_pending"] = mid
    save()
    effective_load_timeout = float(load_timeout_s)
    if work_cutoff is not None:
        remaining_load = work_cutoff - time.monotonic()
        if remaining_load <= 0:
            _fail(f"packed load {mid} work deadline expired")
        effective_load_timeout = min(effective_load_timeout, remaining_load)
    try:
        code, body = client.request(
            "POST", f"/admin/models/{mid}/load", timeout=effective_load_timeout,
        )
    except QueueError as exc:
        _record_uncertain_pack_load(client, mid, entry, checkpoint, exc, save)
    entry["load_pending"] = False
    checkpoint.pop("load_pending", None)
    _check_pack_load_http(code, body, mid, save)
    loaded_here.append(mid)
    entry["loaded_by_queue"] = True
    entry["loaded_here"] = True
    entry["started_utc"] = utc_now()
    if mid not in checkpoint["owned_models"]:
        checkpoint["owned_models"].append(mid)
    save()
    loaded_doc = wait_for_state(client, mid, RESIDENT_STATES, effective_load_timeout)
    loaded_generations[mid] = _verify_pack_loaded_generation(
        mid, before_gen, loaded_doc, entry, save,
    )
    try:
        snap = _assert_pack_residency(
            loaded_doc,
            manifest,
            set(loaded_here) | {mid},
            stage=f"after load {mid}",
            allow_resident=allow_resident,
        )
    except Exception as exc:
        entry["failed_residency_snapshot"] = residency_snapshot(loaded_doc)
        entry["residency_failure"] = str(exc)
        save()
        raise
    entry["cards_actual"] = snap["models"][mid]["cards"]
    entry["fleet_loaded"] = snap
    save()


def _unload_pack_owned(
    client: RadianceClient,
    all_model_ids: list[str],
    checkpoint: dict[str, Any],
    loaded_here: list[str],
    loaded_generations: dict[str, tuple[Any, Any, Any]],
    cleanup_errors: list[str],
    *,
    reason: str,
    queue_deadline: float | None,
    unload_timeout_s: int,
    set_client_deadline: Callable[[float | None], None],
    save: Callable[[], None],
    allow_resident: frozenset[str],
) -> None:
    if queue_deadline is not None:
        set_client_deadline(queue_deadline)
    owned = [mid for mid in reversed(loaded_here) if mid in all_model_ids]
    for mid in owned:
        entry = checkpoint["models"].setdefault(mid, {"commands": {}})
        try:
            expected_gen = loaded_generations.get(mid)
            if expected_gen is None or not _is_valid_generation(expected_gen):
                _fail(f"refusing to unload {mid}: missing generation evidence")
            effective_timeout: float = float(unload_timeout_s)
            if queue_deadline is not None:
                remaining_unload = queue_deadline - time.monotonic()
                if remaining_unload <= 0:
                    _fail("teardown deadline expired before unload")
                effective_timeout = min(effective_timeout, remaining_unload)
            doc, _ = unload_model(
                client,
                mid,
                timeout_s=math.ceil(effective_timeout),
                expected_generation=expected_gen,
                allow_resident=allow_resident,
            )
            entry["unloaded_by_queue"] = True
            entry["fleet_after"] = residency_snapshot(doc)
            if mid in checkpoint.get("owned_models", []):
                checkpoint["owned_models"].remove(mid)
            save()
        except _PACKED_RECOVERABLE as exc:
            msg = f"{reason} unload {mid}: {exc.__class__.__name__}: {exc}"
            entry["cleanup_error"] = msg
            cleanup_errors.append(msg)
            save()
            print(f"[packed] CLEANUP FAILED {msg}", flush=True)
    loaded_here.clear()


def _open_worker_relay(
    relay_factory: RelayFactory,
    mid: str,
    active_expected: tuple[str, ...],
    active_expected_cards: tuple[tuple[str, tuple[int, ...]], ...] = (),
) -> relay.ScopedRelay:
    params = list(inspect.signature(relay_factory).parameters.values())
    has_varargs = any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params)
    if len(params) >= _RELAY_CARDS_ARITY or has_varargs:
        return relay_factory(mid, active_expected, active_expected_cards)
    if len(params) > 1:
        return relay_factory(mid, active_expected)
    return relay_factory(mid)


def _record_packed_step_result(
    entry: dict[str, Any],
    key: str,
    *,
    rc: int,
    run_exc: Exception | None,
    residency_error: Exception | None,
    validation_error: Exception | None,
    after_snap: dict[str, Any] | None,
    validation: dict[str, Any] | None,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
    lock: threading.Lock,
) -> None:
    ok_state = (
        run_exc is None
        and residency_error is None
        and validation_error is None
        and rc == 0
    )
    with lock:
        record = entry["commands"][key]
        record.update(
            {
                "returncode": rc,
                "state": "completed" if ok_state else "failed",
                "finished_utc": utc_now(),
                "snapshot_after": after_snap,
                "validation": validation,
            },
        )
        if run_exc is not None:
            record["failure"] = f"{run_exc.__class__.__name__}: {run_exc}"
        if residency_error is not None:
            record["residency_error"] = str(residency_error)
        if validation_error is not None:
            record["failure"] = str(validation_error)
        atomic_write(checkpoint_path, checkpoint)


def _execute_packed_step(
    client: RadianceClient,
    manifest: dict[str, Any],
    mid: str,
    key: str,
    suite: str,
    argv: list[str],
    env: dict[str, str],
    entry: dict[str, Any],
    *,
    timeout: float,
    loaded_here: list[str],
    packed_ids: set[str],
    post_load_snapshot: dict[str, Any],
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
    lock: threading.Lock,
    stop_event: threading.Event,
    allow_resident: frozenset[str],
) -> None:
    rc = 0
    run_exc: Exception | None = None
    try:
        rc = run_command(argv, env, timeout_s=timeout, stop_event=stop_event)
    except _PACKED_RECOVERABLE as exc:
        run_exc = exc
    residency_error: Exception | None = None
    after_snap: dict[str, Any] | None = None
    try:
        after_snap = _assert_pack_residency(
            client.fleet(),
            manifest,
            packed_ids & set(loaded_here),
            stage=f"{mid} after {key}",
            baseline=post_load_snapshot,
            allow_pack_busy=True,
            allow_resident=allow_resident,
        )
    except _PACKED_RECOVERABLE as exc:
        residency_error = exc
    validation = None
    validation_error: Exception | None = None
    if run_exc is None and residency_error is None and rc == 0:
        validation = validate_results.validate_command_results(suite, argv)
        if not validation["ok"]:
            msg = (
                f"result validation failed for {suite}: "
                + "; ".join(validation.get("errors") or [])
            )
            validation_error = QueueError(msg)
    _record_packed_step_result(
        entry,
        key,
        rc=rc,
        run_exc=run_exc,
        residency_error=residency_error,
        validation_error=validation_error,
        after_snap=after_snap,
        validation=validation,
        checkpoint_path=checkpoint_path,
        checkpoint=checkpoint,
        lock=lock,
    )
    for err in (run_exc, residency_error, validation_error):
        if err is not None:
            raise err
    if rc != 0:
        _fail(f"command {key} for {mid} failed with exit {rc}")


def _verify_packed_worker_outputs(
    mid: str,
    commands: list[tuple[str, list[str]]],
    entry: dict[str, Any],
    *,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
    lock: threading.Lock,
) -> None:
    for index, (suite, argv) in enumerate(commands):
        key = f"{index:02d}:{suite}"
        record = entry["commands"].get(key)
        if not record or record.get("state") != "completed":
            _fail(f"{mid} {key} is not completed")
        validation = validate_results.validate_command_results(suite, argv)
        with lock:
            record["validation"] = validation
            atomic_write(checkpoint_path, checkpoint)
        if not validation["ok"]:
            _fail(
                f"{mid} {key} result validation failed: "
                + "; ".join(validation.get("errors") or []),
            )


def _check_packed_leftovers(run_sandbox_root: Path, cleanup_errors: list[str]) -> None:
    if leftovers := process_leftovers():
        cleanup_errors.append("leftover processes: " + "; ".join(leftovers[:3]))
    if run_sandbox_root.exists():
        leftover_dirs = sorted(path.name for path in run_sandbox_root.iterdir())
        if leftover_dirs:
            cleanup_errors.append(
                "leftover sandbox directories: " + ", ".join(leftover_dirs[:5]),
            )
        elif (rmdir_error := _remove_empty_run_sandbox(run_sandbox_root)) is not None:
            cleanup_errors.append(rmdir_error)


def _finalize_packed_cleanup(
    client: RadianceClient,
    manifest: dict[str, Any],
    checkpoint: dict[str, Any],
    loaded_here: list[str],
    worker_errors: list[BaseException],
    cleanup_errors: list[str],
    *,
    run_sandbox_root: Path,
    drain_timeout_s: int,
    queue_deadline: float | None,
    set_client_deadline: Callable[[float | None], None],
    unload_owned: Callable[[str], None],
    save: Callable[[], None],
    allow_resident: frozenset[str],
) -> int:
    if queue_deadline is not None:
        set_client_deadline(queue_deadline)
    try:
        _wait_pack_idle(client, manifest, set(loaded_here), drain_timeout_s)
    except _PACKED_RECOVERABLE as exc:
        cleanup_errors.append(str(exc))
    unload_owned("cleanup")
    _check_packed_leftovers(run_sandbox_root, cleanup_errors)
    final_doc = client.fleet()
    checkpoint["fleet_final"] = residency_snapshot(final_doc)
    checkpoint["finished_utc"] = utc_now()
    if cleanup_errors:
        checkpoint["cleanup_errors"] = cleanup_errors
    save()
    try:
        _assert_pack_residency(
            final_doc,
            manifest,
            set(),
            stage="after cleanup",
            allow_resident=allow_resident,
        )
    except QueueError as exc:
        if not cleanup_errors:
            cleanup_errors.append(str(exc))
    if cleanup_errors:
        prefix = f"packed cleanup failed ({worker_errors[0]}): " if worker_errors else "packed cleanup failed: "
        _fail(prefix + "; ".join(cleanup_errors))
    if worker_errors:
        _fail(
            f"packed run failed: {worker_errors[0].__class__.__name__}: "
            f"{worker_errors[0]}",
        )
    print(f"[packed] complete run={manifest['run_id']} fleet clean", flush=True)
    return 0


def _run_packed_load_phase(
    client: RadianceClient,
    manifest: dict[str, Any],
    pending_specs: list[dict[str, Any]],
    checkpoint: dict[str, Any],
    loaded_here: list[str],
    loaded_generations: dict[str, tuple[Any, Any, Any]],
    cleanup_errors: list[str],
    worker_errors: list[BaseException],
    errors_lock: threading.Lock,
    *,
    out_dir: Path,
    scratch_root: Path,
    run_sandbox_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    load_timeout_s: int,
    drain_timeout_s: int,
    work_cutoff: float | None,
    queue_deadline: float | None,
    set_client_deadline: Callable[[float | None], None],
    unload_owned: Callable[[str], None],
    save: Callable[[], None],
    allow_resident: frozenset[str],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    try:
        run_sandbox_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        checkpoint["disk_before"] = check_disk(
            [out_dir, scratch_root],
            min_free_gb=min_free_gb,
            min_tmp_mb=min_tmp_mb,
            require_clean_sandbox=True,
            sandbox_root=run_sandbox_root,
        )
        before_doc = client.fleet()
        assert_fleet_idle(before_doc, allow_resident=allow_resident)
        before_snap = _assert_pack_residency(
            before_doc, manifest, set(), stage="before packed load", allow_resident=allow_resident,
        )
        checkpoint["fleet_before"] = before_snap
        checkpoint["owned_models"] = []
        save()
        for spec in pending_specs:
            _load_pack_spec(
                client,
                manifest,
                spec,
                checkpoint,
                loaded_here,
                loaded_generations,
                work_cutoff=work_cutoff,
                load_timeout_s=load_timeout_s,
                save=save,
                allow_resident=allow_resident,
            )
        post_load_snapshot = _assert_pack_residency(
            client.fleet(),
            manifest,
            set(loaded_here),
            stage="packed batch loaded",
            allow_resident=allow_resident,
        )
        checkpoint["fleet_packed"] = post_load_snapshot
        save()
    except Exception as exc:
        with errors_lock:
            worker_errors.append(exc)
        rollback_errors: list[str] = []
        if queue_deadline is not None:
            set_client_deadline(queue_deadline)
        if loaded_here:
            try:
                _wait_pack_idle(client, manifest, set(loaded_here), drain_timeout_s)
            except _PACKED_RECOVERABLE as drain_exc:
                rollback_errors.append(str(drain_exc))
            unload_owned("rollback")
            rollback_errors.extend(cleanup_errors)
        _remove_empty_run_sandbox(run_sandbox_root)
        checkpoint["rollback_failure"] = str(exc)
        if rollback_errors:
            checkpoint["rollback_cleanup_errors"] = rollback_errors
        save()
        if rollback_errors:
            _fail_from(
                f"packed load failed ({exc}); rollback cleanup failed: "
                + "; ".join(rollback_errors),
                exc,
            )
        raise
    return before_doc, before_snap, post_load_snapshot


def _run_packed_worker(
    client: RadianceClient,
    manifest: dict[str, Any],
    spec: dict[str, Any],
    all_model_ids: list[str],
    active_expected: tuple[str, ...],
    active_expected_cards: tuple[tuple[str, tuple[int, ...]], ...],
    commands: list[tuple[str, list[str]]],
    timeouts: list[int],
    checkpoint: dict[str, Any],
    loaded_here: list[str],
    post_load_snapshot: dict[str, Any],
    worker_errors: list[BaseException],
    *,
    env_base: dict[str, str],
    out_dir: Path,
    scratch_root: Path,
    run_sandbox_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    work_cutoff: float | None,
    pack_server_version: str,
    checkpoint_path: Path,
    lock: threading.Lock,
    errors_lock: threading.Lock,
    stop_event: threading.Event,
    save: Callable[[], None],
    relay_factory: RelayFactory | None,
    allow_resident: frozenset[str],
) -> None:
    mid = spec["id"]
    packed_ids = set(all_model_ids)
    entry = checkpoint["models"].setdefault(mid, {"commands": {}})
    env = dict(env_base)
    env["BENCH_FLEET_GUARD"] = "radiance"
    env["BENCH_REAL_ISSUES_SCRATCH"] = str(scratch_root / mid)
    env["BENCH_EXECUTION_MODE"] = manifest["execution_mode"]
    env["BENCH_HOST"] = manifest["host"]
    env["BENCH_RUN_ID"] = manifest["run_id"]
    env["BENCH_PACK_MODELS"] = ",".join(all_model_ids)
    env["PI_SANDBOX_ROOT"] = str(run_sandbox_root)
    if pack_server_version and not str(env.get("BENCH_SERVER_VERSION") or "").strip():
        env["BENCH_SERVER_VERSION"] = pack_server_version
    scoped: relay.ScopedRelay | None = None
    try:
        if relay_factory is not None:
            scoped = _open_worker_relay(
                relay_factory, mid, active_expected, active_expected_cards,
            )
            commands, env["PI_API_KEY"] = (
                _rewrite_base_url(commands, scoped.base_url),
                scoped.config.worker_token,
            )
        for index, (suite, argv) in enumerate(commands):
            key = f"{index:02d}:{suite}"
            prior = entry["commands"].get(key)
            if prior and prior.get("state") == "completed":
                continue
            if stop_event.is_set():
                entry["cancelled"] = True
                save()
                return
            snap_before = _assert_pack_residency(
                client.fleet(),
                manifest,
                packed_ids & set(loaded_here),
                stage=f"{mid} before {key}",
                baseline=post_load_snapshot,
                allow_pack_busy=True,
                allow_resident=allow_resident,
            )
            check_disk(
                [out_dir, scratch_root],
                min_free_gb=min_free_gb,
                min_tmp_mb=min_tmp_mb,
                require_clean_sandbox=False,
                sandbox_root=run_sandbox_root,
            )
            timeout = float(timeouts[index])
            if work_cutoff is not None:
                remaining_for_cmd = work_cutoff - time.monotonic() - _TERMINATION_GRACE_S
                if remaining_for_cmd <= 0:
                    _fail(f"{mid} {key} insufficient budget before termination grace")
                timeout = min(timeout, remaining_for_cmd)
            with lock:
                entry["commands"][key] = {
                    "suite": suite,
                    "argv": argv,
                    "state": "running",
                    "timeout_s": timeout,
                    "started_utc": utc_now(),
                    "snapshot_before": snap_before,
                }
                atomic_write(checkpoint_path, checkpoint)
            _execute_packed_step(
                client,
                manifest,
                mid,
                key,
                suite,
                argv,
                env,
                entry,
                timeout=timeout,
                loaded_here=loaded_here,
                packed_ids=packed_ids,
                post_load_snapshot=post_load_snapshot,
                checkpoint_path=checkpoint_path,
                checkpoint=checkpoint,
                lock=lock,
                stop_event=stop_event,
                allow_resident=allow_resident,
            )
        _verify_packed_worker_outputs(
            mid,
            commands,
            entry,
            checkpoint_path=checkpoint_path,
            checkpoint=checkpoint,
            lock=lock,
        )
        with lock:
            entry["completed"] = True
            entry["finished_utc"] = utc_now()
            atomic_write(checkpoint_path, checkpoint)
    except _PACKED_RECOVERABLE as exc:
        with lock:
            entry["failure"] = f"{exc.__class__.__name__}: {exc}"
            entry["finished_utc"] = utc_now()
            atomic_write(checkpoint_path, checkpoint)
        stop_event.set()
        with errors_lock:
            worker_errors.append(exc)
    finally:
        if scoped is not None:
            scoped.close()


def _run_packed_threads(
    pending_specs: list[dict[str, Any]],
    *,
    out_dir: Path,
    scratch_root: Path,
    worker_args_for: Callable[[dict[str, Any]], tuple[Any, ...]],
    worker_kwargs: dict[str, Any],
    stop_event: threading.Event,
    errors_lock: threading.Lock,
    worker_errors: list[BaseException],
) -> None:
    threads: list[threading.Thread] = []
    try:
        for spec in pending_specs:
            mid = spec["id"]
            (out_dir / mid).mkdir(parents=True, exist_ok=True, mode=0o700)
            (scratch_root / mid).mkdir(parents=True, exist_ok=True, mode=0o700)
            thread = threading.Thread(
                target=_run_packed_worker,
                args=worker_args_for(spec),
                kwargs=worker_kwargs,
                name=f"pack-{mid}",
            )
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()
    except (OSError, RuntimeError) as exc:
        stop_event.set()
        with errors_lock:
            worker_errors.append(exc)
    finally:
        stop_event.set()
        for thread in threads:
            thread.join()


def _run_packed_queue(
    *,
    client: RadianceClient,
    manifest: dict[str, Any],
    out_dir: Path,
    commands_for_model: CommandsForModel,
    checkpoint_path: Path,
    env_base: dict[str, str],
    scratch_root: Path,
    min_free_gb: float,
    min_tmp_mb: float,
    command_timeout_s: int,
    command_timeouts: dict[str, int] | None,
    load_timeout_s: int,
    unload_timeout_s: int,
    drain_timeout_s: int,
    work_cutoff: float | None,
    queue_deadline: float | None,
    set_client_deadline: Callable[[float | None], None],
    relay_factory: RelayFactory | None = None,
    allow_resident: frozenset[str] = frozenset(),
) -> int:
    if work_cutoff is not None and time.monotonic() >= work_cutoff:
        _fail("packed queue work budget already exhausted")
    manifest = validate_batch_manifest(manifest)
    run_sandbox_root = SANDBOX_ROOT / "runs" / manifest["run_id"]
    checkpoint = _load_pack_checkpoint(
        checkpoint_path, manifest, manifest_fingerprint(manifest),
    )
    lock = threading.Lock()
    all_model_ids = [spec["id"] for spec in manifest["models"]]
    if overlap := allow_resident & set(all_model_ids):
        _fail("allow_resident models overlap packed target models: " + ", ".join(sorted(overlap)))

    def save() -> None:
        with lock:
            atomic_write(checkpoint_path, checkpoint)

    commands_by_model, timeouts_by_model, pending_specs = _prepare_pack_commands(
        manifest, checkpoint, out_dir, commands_for_model, command_timeout_s, command_timeouts,
    )
    if not pending_specs:
        return _finalize_already_completed_pack(
            client,
            manifest,
            checkpoint,
            commands_by_model,
            checkpoint_path=checkpoint_path,
            lock=lock,
            save=save,
            allow_resident=allow_resident,
        )

    loaded_here: list[str] = []
    loaded_generations: dict[str, tuple[Any, Any, Any]] = {}
    cleanup_errors: list[str] = []
    worker_errors: list[BaseException] = []
    errors_lock = threading.Lock()

    def unload_owned(reason: str) -> None:
        _unload_pack_owned(
            client,
            all_model_ids,
            checkpoint,
            loaded_here,
            loaded_generations,
            cleanup_errors,
            reason=reason,
            queue_deadline=queue_deadline,
            unload_timeout_s=unload_timeout_s,
            set_client_deadline=set_client_deadline,
            save=save,
            allow_resident=allow_resident,
        )

    if work_cutoff is not None:
        set_client_deadline(work_cutoff)

    before_doc, before_snap, post_load_snapshot = _run_packed_load_phase(
        client,
        manifest,
        pending_specs,
        checkpoint,
        loaded_here,
        loaded_generations,
        cleanup_errors,
        worker_errors,
        errors_lock,
        out_dir=out_dir,
        scratch_root=scratch_root,
        run_sandbox_root=run_sandbox_root,
        min_free_gb=min_free_gb,
        min_tmp_mb=min_tmp_mb,
        load_timeout_s=load_timeout_s,
        drain_timeout_s=drain_timeout_s,
        work_cutoff=work_cutoff,
        queue_deadline=queue_deadline,
        set_client_deadline=set_client_deadline,
        unload_owned=unload_owned,
        save=save,
        allow_resident=allow_resident,
    )

    stop_event = threading.Event()
    active_expected = tuple(spec["id"] for spec in pending_specs)
    active_expected_cards = tuple((spec["id"], tuple(spec["cards"])) for spec in pending_specs)
    pack_server_version = _fleet_server_version(before_doc, before_snap, post_load_snapshot)
    _run_packed_threads(
        pending_specs,
        out_dir=out_dir,
        scratch_root=scratch_root,
        worker_args_for=lambda spec: (
            client,
            manifest,
            spec,
            all_model_ids,
            active_expected,
            active_expected_cards,
            commands_by_model[spec["id"]],
            timeouts_by_model[spec["id"]],
            checkpoint,
            loaded_here,
            post_load_snapshot,
            worker_errors,
        ),
        worker_kwargs={
            "env_base": env_base,
            "out_dir": out_dir,
            "scratch_root": scratch_root,
            "run_sandbox_root": run_sandbox_root,
            "min_free_gb": min_free_gb,
            "min_tmp_mb": min_tmp_mb,
            "work_cutoff": work_cutoff,
            "pack_server_version": pack_server_version,
            "checkpoint_path": checkpoint_path,
            "lock": lock,
            "errors_lock": errors_lock,
            "stop_event": stop_event,
            "save": save,
            "relay_factory": relay_factory,
            "allow_resident": allow_resident,
        },
        stop_event=stop_event,
        errors_lock=errors_lock,
        worker_errors=worker_errors,
    )

    return _finalize_packed_cleanup(
        client,
        manifest,
        checkpoint,
        loaded_here,
        worker_errors,
        cleanup_errors,
        run_sandbox_root=run_sandbox_root,
        drain_timeout_s=drain_timeout_s,
        queue_deadline=queue_deadline,
        set_client_deadline=set_client_deadline,
        unload_owned=unload_owned,
        save=save,
        allow_resident=allow_resident,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models",
        default=None,
        help=(
            "Comma-separated Radiance model ids in run order "
            "(default: historical four-model solo list)"
        ),
    )
    parser.add_argument("--host", choices=["radiance", "strata", "basalt"], default="radiance")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--api-key-file", type=Path, default=None)
    parser.add_argument(
        "--batch-manifest",
        type=Path,
        help="Packed batch manifest JSON (packed execution, no solo fallback)",
    )
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--matrix-config", type=Path, default=BENCH_DIR / "matrix.toml")
    parser.add_argument("--bank", choices=["a", "b", "all"], default="a")
    parser.add_argument("--suites", help="Comma-separated suites to run")
    parser.add_argument("--real-config", type=Path)
    parser.add_argument("--role-config", type=Path)
    parser.add_argument("--flow-config", type=Path)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--min-free-gb", type=float, default=DEFAULT_MIN_FREE_GB)
    parser.add_argument("--min-tmp-mb", type=float, default=DEFAULT_MIN_TMP_MB)
    parser.add_argument(
        "--command-timeout",
        type=int,
        default=0,
        help="Optional per-command timeout in seconds; 0 means no extra wrapper timeout",
    )
    parser.add_argument("--restore-model")
    parser.add_argument(
        "--stop-on-load-failure",
        action="store_true",
        help="Stop the queue when a model cannot load (default records OOM and continues)",
    )
    parser.add_argument(
        "--allow-resident-models",
        default="",
        help=(
            "Comma-separated Radiance model ids allowed to remain resident, "
            "busy, or pinned on disjoint cards while benchmarks run"
        ),
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser


def _load_matrix_config(matrix_config: Path) -> dict[str, Any]:
    return tomllib.loads(matrix_config.read_text(encoding="utf-8"))
def load_watchdogs(matrix_config: Path) -> dict[str, int]:
    raw = _load_matrix_config(matrix_config).get("watchdogs") or {}
    out: dict[str, int] = {}
    for suite, value in raw.items():
        if isinstance(value, int) and value > 0:
            out[str(suite)] = value
    return out
def load_default_models(matrix_config: Path, *, host: HostName = "radiance") -> list[str]:
    sl = _load_matrix_config(matrix_config).get("shortlist") or {}
    if not (models := [str(i).strip() for i in ((sl.get("radiance_tp2_pack") or []) + (sl.get("radiance_tp4") or []) if host == "radiance" else (sl.get("solo") or [])) if str(i).strip()]):
        _fail(f"matrix [shortlist] defines no default models for host {host!r}")
    return models
def load_samplers(matrix_config: Path) -> dict[str, tuple[tuple[str, Any], ...]]:
    if not isinstance(raw := _load_matrix_config(matrix_config).get("samplers") or {}, dict):
        _fail("matrix [samplers] must be a table")
    try:
        return {str(mid): relay.validate_sampler_overrides(tbl) for mid, tbl in raw.items()}
    except relay.RelayError as exc:
        _fail_from(f"invalid sampler config: {exc}", None)
def _relay_factory(upstream_url: str, upstream_token: str, samplers: dict[str, Any], *, expose_fleet_guard: bool, expected_models: tuple[str, ...] = (), allow_resident: tuple[str, ...] = ()) -> RelayFactory:
    def _build(
        m: str,
        override_expected: tuple[str, ...] | None = None,
        override_expected_cards: tuple[tuple[str, tuple[int, ...]], ...] = (),
    ) -> relay.ScopedRelay:
        return relay.ScopedRelay(
            relay.RelayConfig(
                upstream_url=upstream_url,
                upstream_token=upstream_token,
                allowed_model=m,
                worker_token=secrets.token_urlsafe(32),
                sampler_overrides=samplers.get(m, ()),
                expose_fleet_guard=expose_fleet_guard,
                expected_models=override_expected or expected_models or (m,),
                allow_resident=allow_resident,
                expected_cards=override_expected_cards,
            ),
        )

    return _build


def _run_dry_run(
    args: argparse.Namespace,
    selected: set[str] | None,
    allow_resident: frozenset[str],
    watchdogs: dict[str, int],
    default_models: list[str],
) -> int:
    if args.batch_manifest:
        try:
            manifest = load_batch_manifest(args.batch_manifest)
        except QueueError as exc:
            print(f"[queue] FAIL-CLOSED: {exc}", file=sys.stderr)
            return 1
        models = [spec["id"] for spec in manifest["models"]]
        execution_mode = manifest["execution_mode"]
        label = "batch manifest"
    else:
        models = (
            [item.strip() for item in args.models.split(",") if item.strip()]
            if args.models
            else default_models
        )
        execution_mode = "solo"
        label = "--models"
    if overlap := allow_resident & set(models):
        print(
            f"--allow-resident-models overlaps {label} targets: "
            + ", ".join(sorted(overlap)),
            file=sys.stderr,
        )
        return 2
    for model in models:
        commands = build_commands(
            matrix_config=args.matrix_config,
            bank=args.bank,
            suites=selected,
            model=model,
            out_dir=args.out_dir / model,
            base_url=args.base_url or "https://runtime.invalid/v1",
            real_config=args.real_config,
            role_config=args.role_config,
            flow_config=args.flow_config,
            parallel=args.parallel,
            execution_mode=execution_mode,
            host=args.host,
        )
        for suite, command in commands:
            timeout = watchdogs.get(suite, args.command_timeout)
            print(
                f"[{model}/{suite}] timeout={timeout}s "
                + " ".join(str(part) for part in command),
            )
    return 0


def _validate_live_args(args: argparse.Namespace, selected: set[str] | None) -> str | None:
    if args.bank in ("a", "all") and selected:
        if "role_chain" in selected and not args.role_config:
            return "--role-config is required for role_chain"
        if "real_issues" in selected and not args.real_config:
            return "--real-config is required for real_issues"
    return None


def _dispatch_live_queue(
    args: argparse.Namespace,
    selected: set[str] | None,
    allow_resident: frozenset[str],
    watchdogs: dict[str, int],
    samplers: dict[str, Any],
    default_models: list[str],
    out_dir: Path,
    checkpoint_path: Path,
    scratch: Path,
) -> int:
    root_url, token = (
        load_radiance_endpoint()
        if args.host == "radiance"
        else (
            args.base_url or "",
            args.api_key_file.read_text(encoding="utf-8").strip() if args.api_key_file else "",
        )
    )
    if not root_url:
        _fail(f"--base-url is required for --host {args.host}")
    v1_url, client = (
        (root_url + "/v1", RadianceClient(root_url, token))
        if args.host == "radiance"
        else (root_url, None)
    )
    env_base = {
        name: os.environ[name]
        for name in ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "BENCH_SERVER_VERSION")
        if name in os.environ
    }
    if args.batch_manifest:
        if client is None:
            _fail("--batch-manifest requires --host radiance")
        manifest = load_batch_manifest(args.batch_manifest)
        if overlap := allow_resident & {s["id"] for s in manifest["models"]}:
            print(
                "--allow-resident-models overlaps batch manifest targets: "
                + ", ".join(sorted(overlap)),
                file=sys.stderr,
            )
            return 2
        return packed_queue(
            client=client,
            manifest=manifest,
            out_dir=out_dir,
            commands_for_model=lambda model, out: build_commands(
                matrix_config=args.matrix_config,
                bank=args.bank,
                suites=selected,
                model=model,
                out_dir=out,
                base_url=v1_url,
                real_config=args.real_config,
                role_config=args.role_config,
                flow_config=args.flow_config,
                parallel=args.parallel,
                execution_mode=manifest["execution_mode"],
            ),
            checkpoint_path=checkpoint_path,
            env_base=env_base,
            scratch_root=scratch,
            min_free_gb=args.min_free_gb,
            min_tmp_mb=args.min_tmp_mb,
            command_timeout_s=args.command_timeout,
            command_timeouts=watchdogs,
            relay_factory=_relay_factory(
                root_url,
                token,
                samplers,
                expose_fleet_guard=True,
                expected_models=(),
                allow_resident=tuple(sorted(allow_resident)),
            ),
            allow_resident=allow_resident,
        )
    models = (
        [item.strip() for item in args.models.split(",") if item.strip()]
        if args.models
        else default_models
    )
    if not models:
        print("--models requires at least one model id", file=sys.stderr)
        return 2
    if overlap := allow_resident & set(models):
        print(
            "--allow-resident-models overlaps --models targets: "
            + ", ".join(sorted(overlap)),
            file=sys.stderr,
        )
        return 2
    return queue(
        client=client,
        models=models,
        out_dir=out_dir,
        commands_for_model=lambda model, out: build_commands(
            matrix_config=args.matrix_config,
            bank=args.bank,
            suites=selected,
            model=model,
            out_dir=out,
            base_url=v1_url,
            real_config=args.real_config,
            role_config=args.role_config,
            flow_config=args.flow_config,
            parallel=args.parallel,
            execution_mode="solo",
            host=args.host,
        ),
        checkpoint_path=checkpoint_path,
        env_base=env_base,
        scratch_root=scratch,
        min_free_gb=args.min_free_gb,
        min_tmp_mb=args.min_tmp_mb,
        command_timeout_s=args.command_timeout,
        command_timeouts=watchdogs,
        restore_model=args.restore_model,
        continue_on_load_failure=not args.stop_on_load_failure,
        relay_factory=_relay_factory(
            root_url,
            token,
            samplers,
            expose_fleet_guard=args.host == "radiance",
            allow_resident=tuple(sorted(allow_resident)),
        ),
        host=args.host,
        solo_base_url=v1_url if client is None else None,
        solo_api_key=token if client is None else "",
        allow_resident=allow_resident,
    )


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    selected = (
        {name.strip() for name in args.suites.split(",") if name.strip()}
        if args.suites
        else None
    )
    allow_resident = frozenset(
        item.strip() for item in (args.allow_resident_models or "").split(",") if item.strip()
    )
    if args.batch_manifest and args.models:
        print("--models cannot be combined with --batch-manifest", file=sys.stderr)
        return 2
    if args.batch_manifest and args.host != "radiance":
        print("--batch-manifest is only supported for --host radiance", file=sys.stderr)
        return 2
    try:
        watchdogs, samplers = load_watchdogs(args.matrix_config), load_samplers(args.matrix_config)
        default_models = (
            []
            if (args.models or args.batch_manifest)
            else load_default_models(args.matrix_config, host=args.host)
        )
    except (OSError, tomllib.TOMLDecodeError, QueueError) as exc:
        print(f"[queue] cannot read matrix config: {exc}", file=sys.stderr)
        return 2
    if args.dry_run:
        return _run_dry_run(args, selected, allow_resident, watchdogs, default_models)
    if err := _validate_live_args(args, selected):
        print(err, file=sys.stderr)
        return 2
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    checkpoint_path = args.checkpoint or (out_dir / "checkpoint.json")
    scratch = out_dir / ".scratch"
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    SANDBOX_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = out_dir / ".queue.lock"
    lock_file = lock_path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        print(f"another queue holds {lock_path}", file=sys.stderr)
        return 2
    try:
        return _dispatch_live_queue(
            args,
            selected,
            allow_resident,
            watchdogs,
            samplers,
            default_models,
            out_dir,
            checkpoint_path,
            scratch,
        )
    except (QueueError, relay.RelayError, OSError, SystemExit) as exc:
        print(f"[queue] FAIL-CLOSED: {exc}", flush=True)
        return 1
    finally:
        lock_file.close()


if __name__ == "__main__":
    raise SystemExit(main())
