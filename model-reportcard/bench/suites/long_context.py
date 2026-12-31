#!/usr/bin/env python3
"""Fail-closed long-context capacity probe for model-reportcard iteration-6.

Measures actual tokenized prompt length, TTFT, decode throughput, multi-needle
cross-file recall (start/middle/end), and live VRAM/host-RAM headroom across
target context bands:
  - Implementer / Bug-Fixer target: 150k-250k tokens
  - Other roles target:             250k-500k tokens

Safety rules:
  - Reserves explicit generation + tool-feedback headroom (default 16,384 tokens).
  - Starts strictly at c=1; increases concurrency only after stable c=1 with
    verified VRAM headroom.
  - Never unloads, unpins, or interrupts other models.
  - Fails closed on HTTP 400/413/500/503, OOM, silent truncation, queue stalls,
    or low VRAM headroom, marking higher bands unsupported explicitly.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import hashlib
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT_DIR = Path(os.environ.get("BENCH_LONG_CONTEXT_OUT", "long-context-results"))
DEFAULT_BANDS = [64000, 128000, 150000, 200000, 250000, 384000, 500000]
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})
_HTTP_OK = 200
_MIN_CAL_TOKENS = 500
_ROLE_150K = 150000
_ROLE_250K = 250000
_ROLE_500K = 500000
ROLE_BANDS = {
    "implementer_bugfixer": [150000, 200000, 250000],
    "other_roles": [250000, 384000, 500000],
}
DEFAULT_RESERVE_TOKENS = 16384
DEFAULT_MIN_VRAM_FREE_C1_GB = 1.0
DEFAULT_MIN_VRAM_FREE_MULTI_C_GB = 2.5


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_synthetic_codebase(
    target_tokens: int,
    seed_tag: str,
    chars_per_token: float = 3.8,
    role: str = "other_roles",
) -> tuple[str, dict[str, str]]:
    """Build deterministic synthetic multi-file repo context with 3 positional needles."""
    def stable_number(suffix: str) -> int:
        digest = hashlib.sha256((seed_tag + suffix).encode("utf-8")).hexdigest()
        return int(digest[:16], 16)

    needles = {
        "alpha_port": f"48{stable_number(':a') % 900 + 100}",
        "beta_code": f"ERR_INV_{stable_number(':b') % 9000 + 1000}",
        "gamma_date": f"2027-{(stable_number(':c') % 9) + 1:02d}-{(stable_number(':d') % 20) + 5:02d}",
    }

    target_chars = max(8000, int(target_tokens * chars_per_token))
    # Each filler block is ~640 chars (~165-175 tokens) of realistic repository code/docs
    block_template = (
        "# File: pkg/module_{idx:05d}/handler.py\n"
        "def process_batch_{idx:05d}(records: list[dict], limit: int = 256) -> dict:\n"
        '    """Validate payload schema, normalize keys, and compute deterministic summary."""\n'
        "    accepted = 0\n"
        "    rejected = 0\n"
        "    checksum = {chk}\n"
        "    for item in records[:limit]:\n"
        "        if item.get('status') in ('ok', 'queued') and item.get('version', 0) >= 2:\n"
        "            accepted += 1\n"
        "            checksum = (checksum * 31 + len(str(item.get('id', '')))) & 0xFFFFFF\n"
        "        else:\n"
        "            rejected += 1\n"
        "    return {{'module': {idx}, 'accepted': accepted, 'rejected': rejected, 'checksum': checksum}}\n\n"
    )
    sample_block = block_template.format(idx=1, chk=1001)
    n_blocks = max(12, target_chars // len(sample_block))

    pos_a = max(1, int(n_blocks * 0.12))
    pos_b = max(pos_a + 1, int(n_blocks * 0.50))
    pos_c = max(pos_b + 1, int(n_blocks * 0.88))

    needle_a_block = (
        "# File: config/config_alpha.toml\n"
        "[service.alpha]\n"
        f"listen_port = {needles['alpha_port']}\n"
        "tls_required = true\n"
        'notes = "Primary ingress listener port for alpha gateway."\n\n'
    )
    needle_b_block = (
        "# File: services/service_beta.py\n"
        "# Invariant guard for cache reconciliation\n"
        f"INVARIANT_FAILURE_CODE = \"{needles['beta_code']}\"\n"
        "def assert_cache_invariant(epoch: int) -> None:\n"
        "    if epoch < 0:\n"
        "        raise RuntimeError(INVARIANT_FAILURE_CODE)\n\n"
    )
    needle_c_block = (
        "# File: docs/release_gamma.md\n"
        "## Deprecation Schedule\n"
        f"- Legacy v1 webhook removal deadline: `{needles['gamma_date']}`\n"
        "- Owner: Platform Core\n\n"
    )

    if role == "implementer_bugfixer":
        intro = (
            "You are acting as an Implementer / Bug-Fixer. Read the repository snapshot carefully "
            "before planning a code change, then answer the final question strictly as JSON.\n\n"
        )
    else:
        intro = (
            "You are acting as an Architect, Reviewer, or Project Manager. Read the repository "
            "snapshot carefully for a handoff report, then answer the final question strictly as JSON.\n\n"
        )
    chunks: list[str] = [intro]
    for i in range(n_blocks):
        if i == pos_a:
            chunks.append(needle_a_block)
        elif i == pos_b:
            chunks.append(needle_b_block)
        elif i == pos_c:
            chunks.append(needle_c_block)
        chunks.append(block_template.format(idx=i, chk=(i * 7919) % 100000))

    chunks.append(
        "\n--- QUESTION ---\n"
        "From the repository snapshot above, extract these exact three values and return ONLY a valid JSON object with keys "
        "`alpha_port`, `beta_code`, and `gamma_date` (no markdown fences, no extra text):\n"
        "1. `alpha_port`: the `listen_port` in `config/config_alpha.toml` (as a string)\n"
        "2. `beta_code`: the `INVARIANT_FAILURE_CODE` string in `services/service_beta.py`\n"
        "3. `gamma_date`: the legacy v1 webhook removal deadline date in `docs/release_gamma.md`\n",
    )
    return "".join(chunks), needles


def grade_needles(response_text: str, needles: dict[str, str]) -> dict[str, Any]:
    """Check whether all 3 needles were accurately recalled."""
    text = response_text or ""
    parsed: dict[str, Any] | None = None
    m = re.search(r"\{[^{}]*\}", text, flags=re.DOTALL)
    if m:
        try:
            parsed = json.loads(m.group(0))
        except json.JSONDecodeError:
            parsed = None

    hits: dict[str, bool] = {}
    for k, expected in needles.items():
        if isinstance(parsed, dict) and str(parsed.get(k, "")).strip() == expected:
            hits[k] = True
        else:
            hits[k] = expected in text

    hit_count = sum(1 for v in hits.values() if v)
    return {
        "json_parsed": parsed is not None,
        "hits": hits,
        "needles_hit": hit_count,
        "needles_total": len(needles),
        "recall_pass": hit_count == len(needles),
    }


def _open_http(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 15,
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
        msg = f"unsupported URL {url!r}"
        raise ValueError(msg)
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = conn_cls(parsed.netloc, timeout=timeout)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    conn.request(method, path, body=data, headers=headers or {})
    return conn, conn.getresponse()


def query_models_info(base_url: str, api_key: str, model_id: str) -> dict[str, Any]:
    """Fetch /models metadata (e.g., max_model_len) without raising on optional fields."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        conn, resp = _open_http(
            "GET",
            base_url.rstrip("/") + "/models",
            headers=headers,
            timeout=15,
        )
        with contextlib.closing(conn), resp:
            if resp.status >= http.client.BAD_REQUEST:
                return {}
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        for m in doc.get("data", []):
            if m.get("id") == model_id:
                return m
    except (http.client.HTTPException, OSError, TimeoutError, ValueError, json.JSONDecodeError):
        return {}
    return {}


def admin_req(base_url: str, api_key: str, path: str, timeout: int = 20) -> tuple[int, str]:
    root = base_url.rstrip("/").removesuffix("/v1")
    headers = {"X-Api-Key": api_key} if api_key else {}
    try:
        conn, resp = _open_http("GET", root + path, headers=headers, timeout=timeout)
        with contextlib.closing(conn), resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except (http.client.HTTPException, OSError, TimeoutError, ValueError):
        return 0, ""


def _finite_nonneg(val: object) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    fval = float(val)
    return fval if math.isfinite(fval) and fval >= 0.0 else None


def _explicit_card_id(item: dict[str, Any]) -> int | None:
    for key in ("card", "index", "id"):
        if key in item:
            val = item[key]
            if type(val) is int and val >= 0:
                return val
            if isinstance(val, str) and val.isascii() and val.isdigit():
                return int(val)
            return None
    return None


def _extract_free_gb(g: dict[str, Any]) -> float | None:
    free_gb = _finite_nonneg(g.get("vram_free_gb"))
    if free_gb is None and (free_bytes := _finite_nonneg(g.get("free_bytes"))) is not None:
        free_gb = free_bytes / (1024 ** 3)
    if free_gb is None:
        tot = _finite_nonneg(g.get("vram_total_gb"))
        used = _finite_nonneg(g.get("vram_used_gb"))
        if tot is not None and used is not None and tot >= used:
            free_gb = tot - used
    return free_gb


def _parse_card_free_gb(gpus: object) -> dict[str, float]:
    if not isinstance(gpus, list):
        return {}
    card_free_gb: dict[str, float] = {}
    seen_ids: set[int] = set()
    for g in gpus:
        if not isinstance(g, dict):
            return {}
        cid = _explicit_card_id(g)
        if cid is None or cid in seen_ids:
            return {}
        seen_ids.add(cid)
        if (free_gb := _extract_free_gb(g)) is not None:
            card_free_gb[str(cid)] = round(free_gb, 3)
    return card_free_gb


def _parse_valid_cards(info: dict[str, Any] | None) -> tuple[list[int], bool]:
    if not isinstance(info, dict):
        return [], True
    raw = info.get("cards") if info.get("cards") is not None else info.get("gpus")
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return [], False
    cards: list[int] = []
    for item in raw:
        if type(item) is int and item >= 0:
            cards.append(item)
        elif isinstance(item, str) and item.isascii() and item.isdigit():
            cards.append(int(item))
        else:
            return [], False
    if len(set(cards)) != len(cards):
        return [], False
    tp = info.get("tp")
    if tp is not None and (type(tp) is not int or tp <= 0 or len(cards) != tp):
        return [], False
    return cards, True


def _busy_other_models(
    iter_models: list[tuple[str, Any]],
    model_id: str,
    *,
    cards_used: Sequence[int] = (),
    cards_valid: bool = True,
    allow_disjoint_siblings: bool = False,
) -> list[str]:
    own_cards = set(cards_used) if cards_valid else set()
    busy_others: list[str] = []
    for mid, info in iter_models:
        if mid == model_id or not isinstance(info, dict):
            continue
        active = int(info.get("active_requests", info.get("active", info.get("in_flight", 0))) or 0)
        queued = int(info.get("queued_requests", info.get("queued", info.get("waiting", 0))) or 0)
        if active <= 0 and queued <= 0:
            continue
        if allow_disjoint_siblings and own_cards:
            other_cards, other_valid = _parse_valid_cards(info)
            if other_valid and other_cards and own_cards.isdisjoint(other_cards):
                continue
        busy_others.append(mid)
    return busy_others


def _parse_fleet_models(raw: object) -> list[tuple[str, dict[str, Any]]] | None:
    out: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = []
        for elem in raw:
            if not isinstance(elem, dict):
                return None
            items.append((elem.get("id"), elem))
    else:
        return None
    for raw_id, info in items:
        if not isinstance(raw_id, str) or not raw_id.strip() or not isinstance(info, dict):
            return None
        mid = raw_id.strip()
        if mid in seen:
            return None
        seen.add(mid)
        out.append((mid, info))
    return out


def _strict_json_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            msg = f"duplicate JSON object key: {key!r}"
            raise ValueError(msg)
        obj[key] = value
    return obj


def get_radiance_fleet_snapshot(
    base_url: str,
    api_key: str,
    model_id: str,
    *,
    allow_disjoint_siblings: bool = False,
) -> dict[str, Any] | None:
    """Read the Radiance fleet snapshot for live VRAM and residency checks."""
    code, body = admin_req(base_url, api_key, "/admin/fleet", timeout=20)
    if code != _HTTP_OK:
        return None
    try:
        fleet = json.loads(body, object_pairs_hook=_strict_json_object_pairs)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(fleet, dict):
        return None

    iter_models = _parse_fleet_models(fleet.get("models"))
    if iter_models is None:
        return None
    m_info = next((info for mid, info in iter_models if mid == model_id), None)
    cards_used, cards_valid = _parse_valid_cards(m_info)
    gpus = fleet.get("gpus") or fleet.get("cards") or []
    card_free_gb = _parse_card_free_gb(gpus)
    busy_others = _busy_other_models(
        iter_models,
        model_id,
        cards_used=cards_used,
        cards_valid=cards_valid,
        allow_disjoint_siblings=allow_disjoint_siblings,
    )

    if not cards_valid:
        min_free_on_model_cards = None
    elif cards_used:
        min_free_on_model_cards = (
            min(card_free_gb[str(c)] for c in cards_used)
            if all(str(c) in card_free_gb for c in cards_used)
            else None
        )
    else:
        min_free_on_model_cards = min(card_free_gb.values()) if card_free_gb else None

    host_mem = fleet.get("host_memory") or fleet.get("host") or {}
    held = host_mem.get("held_gb")
    budget = host_mem.get("budget_gb")
    if held is None and host_mem.get("held_bytes") is not None:
        held = round(float(host_mem["held_bytes"]) / (1024 ** 3), 3)
    if budget is None and host_mem.get("budget_bytes") is not None:
        budget = round(float(host_mem["budget_bytes"]) / (1024 ** 3), 3)
    return {
        "utc": utc_now(),
        "state": (m_info or {}).get("state"),
        "cards": cards_used,
        "loads": (m_info or {}).get("loads"),
        "unloads": (m_info or {}).get("unloads"),
        "max_model_len": (m_info or {}).get("max_model_len") or (m_info or {}).get("context_length"),
        "card_free_gb": card_free_gb,
        "min_free_gb": min_free_on_model_cards,
        "host_held_gb": held,
        "host_budget_gb": budget,
        "busy_other_models": busy_others,
    }


def _stream_chat_sse(
    resp: Iterable[bytes],
    t0: float,
) -> tuple[float | None, list[str], dict[str, Any], str | None]:
    ttft_ms: float | None = None
    content_parts: list[str] = []
    usage: dict[str, Any] = {}
    finish_reason: str | None = None
    for raw_line in resp:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line or not line.startswith("data:"):
            continue
        body = line[5:].strip()
        if body == "[DONE]":
            break
        try:
            ev = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(ev.get("usage"), dict) and ev["usage"]:
            usage = ev["usage"]
        choices = ev.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        tok = delta.get("content") or ""
        if tok:
            if ttft_ms is None:
                ttft_ms = round((time.monotonic() - t0) * 1000.0, 1)
            content_parts.append(tok)
        if choices[0].get("finish_reason"):
            finish_reason = choices[0]["finish_reason"]
    return ttft_ms, content_parts, usage, finish_reason


def stream_chat_probe(
    base_url: str,
    api_key: str,
    model_id: str,
    prompt: str,
    max_tokens: int = 256,
    timeout_s: int = 1200,
) -> dict[str, Any]:
    """Send a single streaming chat completion request and measure TTFT + tokens."""
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.monotonic()
    ttft_ms: float | None = None
    try:
        conn, resp = _open_http(
            "POST",
            base_url.rstrip("/") + "/chat/completions",
            headers=headers,
            data=data,
            timeout=timeout_s,
        )
        with contextlib.closing(conn), resp:
            http_status = resp.status
            if http_status >= http.client.BAD_REQUEST:
                err_body = resp.read().decode("utf-8", errors="replace")[:300]
                return {
                    "ok": False,
                    "http_status": http_status,
                    "wall_s": round(time.monotonic() - t0, 3),
                    "ttft_ms": ttft_ms,
                    "prompt_tokens": None,
                    "completion_tokens": None,
                    "decode_tps": None,
                    "finish_reason": None,
                    "response_excerpt": "",
                    "error": f"HTTP {http_status}: {err_body}",
                }
            ttft_ms, content_parts, usage, finish_reason = _stream_chat_sse(resp, t0)
        wall_s = round(time.monotonic() - t0, 3)
        text = "".join(content_parts)
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        decode_s = max(0.001, wall_s - (ttft_ms / 1000.0)) if ttft_ms is not None else wall_s
        decode_tps = round(float(completion_tokens) / decode_s, 2) if completion_tokens else None
        return {
            "ok": True,
            "http_status": http_status,
            "wall_s": wall_s,
            "ttft_ms": ttft_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "decode_tps": decode_tps,
            "finish_reason": finish_reason,
            "response_excerpt": text[:400],
            "error": None,
        }
    except (http.client.HTTPException, OSError, TimeoutError, ValueError) as exc:
        return {
            "ok": False,
            "http_status": None,
            "wall_s": round(time.monotonic() - t0, 3),
            "ttft_ms": ttft_ms,
            "prompt_tokens": None,
            "completion_tokens": None,
            "decode_tps": None,
            "finish_reason": None,
            "response_excerpt": "",
            "error": f"{type(exc).__name__}: {str(exc)[:240]}",
        }


def resolve_host_creds(_host: str, base_url_arg: str | None, model_arg: str | None, api_key_file: str | None = None) -> tuple[str, str, str]:
    url = base_url_arg or os.environ.get("BENCH_BASE_URL")
    key = os.environ.get("PI_API_KEY", "")
    if api_key_file:
        key = Path(api_key_file).read_text(encoding="utf-8").strip()
    if not url:
        msg = "--base-url or BENCH_BASE_URL is required"
        raise ValueError(msg)
    if not model_arg:
        msg = "--model is required"
        raise ValueError(msg)
    return url, key, model_arg


def _dry_run_bands(bands: list[int], role: str) -> int:
    print("[dry-run] verifying synthetic prompt builder + needle grader")
    for b in bands:
        prompt, needles = build_synthetic_codebase(
            b, seed_tag=f"dry-{role}-{b}", role=role,
        )
        fake_resp = json.dumps(needles)
        graded = grade_needles(fake_resp, needles)
        if not graded["recall_pass"]:
            msg = f"dry-run grading failed for {b}"
            raise RuntimeError(msg)
        print(f"  band={b:>7d} chars={len(prompt):>9d} needles={needles} recall_pass={graded['recall_pass']}")
    print("[dry-run] OK")
    return 0


def _check_pre_band_fleet(
    band: int,
    base_url: str,
    api_key: str,
    model_id: str,
    min_vram_req: float,
    *,
    allow_disjoint_siblings: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    fleet_before = get_radiance_fleet_snapshot(
        base_url,
        api_key,
        model_id,
        allow_disjoint_siblings=allow_disjoint_siblings,
    )
    if fleet_before is None:
        reason = "fleet_api_unreachable"
        return None, {"target_tokens": band, "status": "aborted_fail_closed", "reason": reason}, reason
    if fleet_before["busy_other_models"]:
        reason = f"other_models_busy:{fleet_before['busy_other_models']}"
        return None, {"target_tokens": band, "status": "aborted_fail_closed", "reason": reason}, reason
    if fleet_before["min_free_gb"] is None:
        reason = "pre_band_vram_headroom_unknown"
        return None, {"target_tokens": band, "status": "aborted_fail_closed", "reason": reason}, reason
    if fleet_before["min_free_gb"] < min_vram_req:
        reason = f"low_vram_headroom ({fleet_before['min_free_gb']}G < {min_vram_req}G)"
        return None, {
            "target_tokens": band,
            "status": "unsupported",
            "reason": reason,
            "vram_free_gb_before": fleet_before["min_free_gb"],
        }, reason
    return fleet_before, None, None


def _classify_band_outcome(
    band: int,
    host: str,
    worker_results: list[dict[str, Any]],
    fleet_after: dict[str, Any] | None,
    *,
    residency_changed: bool,
) -> tuple[str, str, str | None, int | None]:
    actual_tokens = [r["prompt_tokens"] for r in worker_results if r.get("prompt_tokens") is not None]
    min_actual_tokens = min(actual_tokens) if actual_tokens else None
    truncated = (min_actual_tokens is not None) and (min_actual_tokens < int(band * 0.90))
    all_ok = all(r["ok"] for r in worker_results)
    all_recalled = all(r["grade"]["recall_pass"] for r in worker_results)
    if host == "radiance" and fleet_after is None:
        reason = "post_band_fleet_snapshot_missing"
        return "aborted_fail_closed", reason, reason, min_actual_tokens
    if host == "radiance" and (fleet_after or {}).get("min_free_gb") is None:
        reason = "post_band_vram_headroom_unknown"
        return "aborted_fail_closed", reason, reason, min_actual_tokens
    if not all_ok:
        err_msg = "; ".join(r["error"] for r in worker_results if r.get("error"))
        reason = f"request_failed: {err_msg}"
        return "unsupported", reason, reason, min_actual_tokens
    if truncated:
        reason = f"silent_truncation (actual_prompt_tokens={min_actual_tokens} < 90% of {band})"
        return "unsupported", reason, reason, min_actual_tokens
    if residency_changed:
        reason = "residency_changed_during_probe"
        return "attribution_uncertain", reason, reason, min_actual_tokens
    if not all_recalled:
        hits_str = ",".join(f"{r['grade']['needles_hit']}/{r['grade']['needles_total']}" for r in worker_results)
        reason = f"needle_recall_failed ({hits_str})"
        stop = reason if all(r["grade"]["needles_hit"] == 0 for r in worker_results) else None
        return "degraded_recall", reason, stop, min_actual_tokens
    return "supported", "pass", None, min_actual_tokens


def _run_band(
    args: argparse.Namespace,
    band: int,
    *,
    base_url: str,
    api_key: str,
    model_id: str,
    model_key: str,
    chars_per_token: float,
    min_vram_req: float,
) -> tuple[dict[str, Any], str | None, bool]:
    allow_disjoint = bool(getattr(args, "allow_disjoint_siblings", False))
    fleet_before = None
    if args.host == "radiance":
        fleet_before, err_rec, stop_reason = _check_pre_band_fleet(
            band,
            base_url,
            api_key,
            model_id,
            min_vram_req,
            allow_disjoint_siblings=allow_disjoint,
        )
        if err_rec is not None:
            return err_rec, stop_reason, False

    t_band = time.monotonic()
    worker_results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = []
        for slot in range(args.concurrency):
            prompt, needles = build_synthetic_codebase(
                band,
                seed_tag=f"{model_key}-{args.role}-{band}-s{slot}",
                chars_per_token=chars_per_token,
                role=args.role,
            )
            futs.append((slot, needles, ex.submit(stream_chat_probe, base_url, api_key, model_id, prompt, 256, args.timeout)))
        for slot, needles, fut in futs:
            res = fut.result()
            grade = grade_needles(res.get("response_excerpt", ""), needles) if res["ok"] else {
                "json_parsed": False, "hits": {}, "needles_hit": 0, "needles_total": 3, "recall_pass": False,
            }
            res["slot"] = slot
            res["grade"] = grade
            worker_results.append(res)
    band_wall_s = round(time.monotonic() - t_band, 3)

    fleet_after = (
        get_radiance_fleet_snapshot(
            base_url,
            api_key,
            model_id,
            allow_disjoint_siblings=allow_disjoint,
        )
        if args.host == "radiance"
        else None
    )
    residency_changed = bool(
        fleet_before
        and fleet_after
        and (fleet_before.get("loads") != fleet_after.get("loads") or fleet_before.get("cards") != fleet_after.get("cards")),
    )
    status, reason, stop_reason, min_actual_tokens = _classify_band_outcome(
        band, args.host, worker_results, fleet_after, residency_changed=residency_changed,
    )
    rec = {
        "target_tokens": band,
        "reserve_tokens": args.reserve_tokens,
        "concurrency": args.concurrency,
        "status": status,
        "reason": reason,
        "band_wall_s": band_wall_s,
        "min_actual_prompt_tokens": min_actual_tokens,
        "ttft_ms": [r["ttft_ms"] for r in worker_results],
        "decode_tps": [r["decode_tps"] for r in worker_results],
        "needles_hit": [f"{r['grade']['needles_hit']}/{r['grade']['needles_total']}" for r in worker_results],
        "residency_changed": residency_changed,
        "vram_free_gb_before": fleet_before["min_free_gb"] if fleet_before else None,
        "vram_free_gb_after": fleet_after["min_free_gb"] if fleet_after else None,
        "host_held_gb_after": fleet_after["host_held_gb"] if fleet_after else None,
        "workers": worker_results,
    }
    print(
        f"[long-ctx] {model_key} c={args.concurrency} band={band:>7d} -> {status} "
        f"(actual={min_actual_tokens}, ttft={rec['ttft_ms']}, needles={rec['needles_hit']}, "
        f"vram_after={rec['vram_free_gb_after']})",
        flush=True,
    )
    return rec, stop_reason, status == "supported"


def _check_radiance_init(
    base_url: str,
    api_key: str,
    model_id: str,
    advertised_max_len: int | None,
    *,
    allow_disjoint_siblings: bool = False,
) -> tuple[bool, int | None]:
    fleet_init = get_radiance_fleet_snapshot(
        base_url,
        api_key,
        model_id,
        allow_disjoint_siblings=allow_disjoint_siblings,
    )
    if fleet_init is None:
        print("FAIL-CLOSED: could not read Radiance /admin/fleet", file=sys.stderr)
        return False, advertised_max_len
    if fleet_init["state"] not in ("resident", "warm", "loaded", "ready"):
        print(f"FAIL-CLOSED: model {model_id} is not loaded on Radiance (state={fleet_init['state']})", file=sys.stderr)
        return False, advertised_max_len
    if fleet_init["busy_other_models"]:
        print(f"FAIL-CLOSED: other Radiance models busy: {fleet_init['busy_other_models']}", file=sys.stderr)
        return False, advertised_max_len
    if advertised_max_len is None and fleet_init.get("max_model_len"):
        advertised_max_len = fleet_init["max_model_len"]
    return True, advertised_max_len


def run_probe(args: argparse.Namespace) -> int:
    role = args.role
    bands = sorted(
        [int(x.strip()) for x in args.bands.split(",") if x.strip()]
        if args.bands
        else list(ROLE_BANDS[role]),
    )
    if args.dry_run:
        return _dry_run_bands(bands, role)

    base_url, api_key, model_id = resolve_host_creds(args.host, args.base_url, args.model, args.api_key_file)
    host_group = "radiance" if args.host == "radiance" else "local"
    model_key = args.model_key or ("gaming-strata" if args.host == "strata" else "legion-basalt" if args.host == "basalt" else model_id)
    out_dir = Path(args.out_dir) / host_group / model_key if args.out_dir else DEFAULT_OUT_DIR / host_group / model_key
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"long-context-{args.role}-c{args.concurrency}.json"
    min_vram_req = (
        args.min_vram_free_gb
        if args.min_vram_free_gb is not None
        else (DEFAULT_MIN_VRAM_FREE_C1_GB if args.concurrency == 1 else DEFAULT_MIN_VRAM_FREE_MULTI_C_GB)
    )

    model_meta = query_models_info(base_url, api_key, model_id)
    advertised_max_len = model_meta.get("max_model_len") or model_meta.get("context_length")

    if args.host == "radiance":
        ok, advertised_max_len = _check_radiance_init(
            base_url,
            api_key,
            model_id,
            advertised_max_len,
            allow_disjoint_siblings=bool(getattr(args, "allow_disjoint_siblings", False)),
        )
        if not ok:
            return 3

    cal_prompt, _ = build_synthetic_codebase(4096, seed_tag=f"cal-{model_key}", role=role)
    cal_res = stream_chat_probe(base_url, api_key, model_id, cal_prompt, max_tokens=64, timeout_s=180)
    chars_per_token = 3.8
    if cal_res["ok"] and cal_res.get("prompt_tokens") and cal_res["prompt_tokens"] > _MIN_CAL_TOKENS:
        chars_per_token = max(2.0, min(6.0, round(len(cal_prompt) / float(cal_res["prompt_tokens"]), 3)))

    band_results: list[dict[str, Any]] = []
    stopped_reason: str | None = None
    max_passed_tokens = 0

    for band in bands:
        if stopped_reason is not None:
            band_results.append({
                "target_tokens": band,
                "status": "unsupported",
                "reason": f"skipped_after_prior_stop: {stopped_reason}",
            })
            continue
        if advertised_max_len is not None and (band + args.reserve_tokens) > int(advertised_max_len):
            band_results.append({
                "target_tokens": band,
                "status": "unsupported",
                "reason": f"exceeds_advertised_max_len ({band}+{args.reserve_tokens} > {advertised_max_len})",
            })
            continue
        rec, stopped_reason, passed = _run_band(
            args,
            band,
            base_url=base_url,
            api_key=api_key,
            model_id=model_id,
            model_key=model_key,
            chars_per_token=chars_per_token,
            min_vram_req=min_vram_req,
        )
        band_results.append(rec)
        if passed:
            max_passed_tokens = band

    summary = {
        "schema_version": 1,
        "utc": utc_now(),
        "host": args.host,
        "host_group": host_group,
        "model_key": model_key,
        "model_id": model_id,
        "role": args.role,
        "concurrency": args.concurrency,
        "execution_mode": args.execution_mode,
        "advertised_max_model_len": advertised_max_len,
        "reserve_tokens": args.reserve_tokens,
        "calibrated_chars_per_token": chars_per_token,
        "max_supported_tokens": max_passed_tokens,
        "role_verdicts": (
            {
                "implementer_bugfixer_150k_250k": "supported" if max_passed_tokens >= _ROLE_150K else "unsupported",
                "implementer_full_250k": "supported" if max_passed_tokens >= _ROLE_250K else "unsupported",
            }
            if args.role == "implementer_bugfixer"
            else {
                "other_roles_250k_500k": "supported" if max_passed_tokens >= _ROLE_250K else "unsupported",
                "other_roles_full_500k": "supported" if max_passed_tokens >= _ROLE_500K else "unsupported",
            }
        ),
        "bands": band_results,
    }
    out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"[long-ctx] saved {out_path} (max_supported={max_passed_tokens})", flush=True)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Fail-closed long-context capacity probe")
    p.add_argument("--host", choices=["radiance", "strata", "basalt"], default="radiance")
    p.add_argument("--base-url", default=None)
    p.add_argument("--api-key-file", default=None)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--execution-mode", choices=["solo", "packed", "unrecorded"], default="unrecorded")
    p.add_argument("--model", default=None)
    p.add_argument("--model-key", default=None)
    p.add_argument("--role", choices=sorted(ROLE_BANDS), default="other_roles")
    p.add_argument("--bands", default=None)
    p.add_argument("--reserve-tokens", type=int, default=DEFAULT_RESERVE_TOKENS)
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--min-vram-free-gb", type=float, default=None)
    p.add_argument("--timeout", type=int, default=1200)
    p.add_argument("--allow-disjoint-siblings", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    return run_probe(p.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
