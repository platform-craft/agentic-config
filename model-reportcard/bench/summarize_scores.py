"""Collect deterministic component profiles and flat/scatter score data.

The flat score is the equal-weight mean delivered requirement progress over
valid planned tasks.  Scatter points are emitted per evaluated iteration with
cumulative task seconds as x and requirement-progress score as y.
"""

from __future__ import annotations

import argparse
import bisect
import itertools
import json
import math
import sys
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol
from urllib import error as url_error
from urllib import parse as url_parse
from urllib import request as url_request

if TYPE_CHECKING:
    import io
    from collections.abc import Callable, Mapping

try:
    from .suites import scoring
except ImportError:
    from suites import scoring

PM_SUITES = frozenset({"workbench", "qmsum", "qmsum-meeting", "pm_meeting"})
DEFAULT_VM_QUERY, DEFAULT_KWH_PRICE, DEFAULT_CURRENCY = 'tapo_power_watts{device="AI-Server"}', 0.18, "EUR"
_MAX_VM_BYTES, _SEC_PER_HR, _W_PER_KW, _HTTP_OK, _PAIR_LEN, _POWER_TOLERANCE_S, _POWER_MAX_GAP_S = 1024 * 1024, 3600.0, 1000.0, 200, 2, 120.0, 600.0
_PLANNED_LEN_6 = 6
_PLANNED_LEN_5 = 5
_PLANNED_LEN_4 = 4
_PLANNED_LEN_3 = 3


class _Opener(Protocol):
    def open(self, fullurl: url_request.Request, timeout: float = ...) -> io.BufferedIOBase: ...


def workflow_for_suite(suite: str) -> Literal["engineering", "pm"]:
    """Return 'pm' for PM suites and 'engineering' otherwise."""
    return "pm" if suite in PM_SUITES else "engineering"


def add_vm_cli_args(parser: argparse.ArgumentParser) -> None:
    """Register shared VictoriaMetrics and electricity cost CLI flags."""
    parser.add_argument("--vm-url")
    parser.add_argument("--vm-query", default=DEFAULT_VM_QUERY)
    parser.add_argument("--vm-step", type=int, default=15)
    parser.add_argument("--kwh-price", type=float, default=DEFAULT_KWH_PRICE)
    parser.add_argument("--currency", default=DEFAULT_CURRENCY)
    parser.add_argument("--power-series", action="append", default=None)
    parser.add_argument("--power-host", default=None)
    parser.add_argument("--version-map", action="append", default=None)


def validate_cli_options(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Validate shared VM and cost CLI options."""
    args.currency = str(args.currency).strip()
    args.power_host = (args.power_host or "").strip() or None
    if not math.isfinite(args.kwh_price) or args.kwh_price < 0.0 or args.vm_step <= 0 or not args.currency:
        parser.error("invalid --kwh-price, --vm-step, or --currency")
    raw_series = args.power_series
    specs = [str(raw_series)] if isinstance(raw_series, (str, Path)) else list(raw_series or ())
    default_series: Path | None = None
    by_host: dict[str, Path] = {}
    for spec in specs:
        candidate = Path(spec)
        if "=" in spec and not candidate.is_file():
            host_key, raw_path = spec.split("=", 1)
            host_key, path = host_key.strip(), Path(raw_path.strip())
            if not host_key or not raw_path.strip() or not path.is_file() or host_key in by_host:
                parser.error(f"invalid or duplicate --power-series spec: {spec}")
            by_host[host_key] = path
        else:
            if not candidate.is_file() or default_series is not None:
                parser.error(f"invalid or duplicate unkeyed --power-series: {candidate}")
            default_series = candidate
    args.power_series = default_series
    args.power_series_by_host = by_host or None
    raw_vmap = getattr(args, "version_map", None)
    vspecs = [raw_vmap] if isinstance(raw_vmap, str) else list(raw_vmap or ()) if isinstance(raw_vmap, (list, tuple)) else []
    ver_by_key: dict[str, str] = {}
    default_ver: str | None = None
    for item in vspecs:
        spec = str(item)
        if "=" in spec:
            key_raw, val_raw = spec.split("=", 1)
            ver_key, ver_val = key_raw.strip(), val_raw.strip()
            if not ver_key or not ver_val or ver_key in ver_by_key:
                parser.error(f"invalid or duplicate --version-map spec: {spec}")
            ver_by_key[ver_key] = ver_val
        else:
            ver_val = spec.strip()
            if not ver_val or default_ver is not None:
                parser.error(f"invalid or duplicate default --version-map spec: {spec}")
            default_ver = ver_val
    args.server_version_by_key = ver_by_key or None
    args.default_server_version = default_ver


def vm_kwargs_from_args(args: argparse.Namespace) -> dict[str, Any]:
    """Extract shared VM, power-series, and cost arguments for summarize()."""
    return {
        "vm_url": args.vm_url,
        "vm_query": args.vm_query,
        "vm_step_s": args.vm_step,
        "kwh_price": args.kwh_price,
        "currency": args.currency,
        "power_series": args.power_series,
        "power_series_by_host": getattr(args, "power_series_by_host", None),
        "power_host": args.power_host,
        "server_version_by_key": getattr(args, "server_version_by_key", None),
        "default_server_version": getattr(args, "default_server_version", None),
    }


def _num(val: object) -> float | None:
    return float(val) if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val) else None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _parse_utc_ts(raw: object) -> float | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp()


def _parse_series_points(raw_values: object) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for pair in raw_values if isinstance(raw_values, list) else ():
        if isinstance(pair, (list, tuple)) and len(pair) == _PAIR_LEN:
            try:
                t, w = float(pair[0]), float(pair[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(t) and math.isfinite(w) and w >= 0.0:
                pts.append((t, w))
    pts.sort()
    return pts


def _integrate_wh(raw_values: object, window_s: float) -> float | None:
    pts = _parse_series_points(raw_values)
    return (pts[0][1] * window_s / _SEC_PER_HR if pts else None) if len(pts) <= 1 else sum(0.5 * (w0 + w1) * (t1 - t0) for (t0, w0), (t1, w1) in itertools.pairwise(pts) if t1 > t0) / _SEC_PER_HR


def _interp_watts(ts: list[float], ws: list[float], target: float) -> float:
    idx = bisect.bisect_left(ts, target)
    if idx <= 0:
        return ws[0]
    if idx >= len(ts):
        return ws[-1]
    if ts[idx] == target:
        return ws[idx]
    t_l, w_l = ts[idx - 1], ws[idx - 1]
    t_r, w_r = ts[idx], ws[idx]
    frac = (target - t_l) / (t_r - t_l) if t_r > t_l else 0.0
    return w_l + frac * (w_r - w_l)


def load_power_series_lookup(
    path: Path,
    *,
    tolerance_s: float = _POWER_TOLERANCE_S,
    max_gap_s: float = _POWER_MAX_GAP_S,
) -> Callable[[str | None, str | None], float | None]:
    """Load a saved VictoriaMetrics query_range JSON and return a Wh lookup."""
    payload = _read_json(path)
    data = payload.get("data") if isinstance(payload, dict) and payload.get("status") == "success" else None
    raw_results = data.get("result") if isinstance(data, dict) and isinstance(data.get("result"), list) else ()
    series: list[tuple[list[float], list[float]]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        pts = _parse_series_points(item.get("values"))
        if pts:
            series.append(([p[0] for p in pts], [p[1] for p in pts]))

    def _lookup(started_utc: str | None, finished_utc: str | None) -> float | None:
        t0, t1 = _parse_utc_ts(started_utc), _parse_utc_ts(finished_utc)
        if t0 is None or t1 is None or t1 <= t0 or not series:
            return None
        whs: list[float] = []
        for ts, ws in series:
            if t0 < ts[0] - tolerance_s or t1 > ts[-1] + tolerance_s:
                continue
            lo = bisect.bisect_right(ts, t0)
            hi = bisect.bisect_left(ts, t1)
            start_i = max(0, lo - 1)
            end_i = min(len(ts) - 1, hi)
            if any(ts[i + 1] - ts[i] > max_gap_s for i in range(start_i, end_i)):
                return None
            win = [
                (t0, _interp_watts(ts, ws, t0)),
                *((ts[i], ws[i]) for i in range(lo, hi)),
                (t1, _interp_watts(ts, ws, t1)),
            ]
            wh = sum(
                0.5 * (w_a + w_b) * (t_b - t_a)
                for (t_a, w_a), (t_b, w_b) in itertools.pairwise(win)
                if t_b > t_a
            ) / _SEC_PER_HR
            whs.append(wh)
        return round(sum(whs), 4) if whs else None

    return _lookup


def query_vm_energy_wh(
    vm_url: str, query: str, started_utc: str | None, finished_utc: str | None,
    *, step_s: int = 15, timeout_s: float = 10.0, opener: _Opener | None = None,
) -> float | None:
    """Query VictoriaMetrics range watts and integrate to Watt-hours."""
    t0, t1 = _parse_utc_ts(started_utc), _parse_utc_ts(finished_utc)
    parsed = url_parse.urlsplit(vm_url or "")
    if not query or step_s <= 0 or t0 is None or t1 is None or t1 <= t0 or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    class _NoRedirect(url_request.HTTPRedirectHandler):
        def redirect_request(self, *_a: object, **_k: object) -> None: return None
    qs = url_parse.urlencode({"query": query, "start": f"{t0:.3f}", "end": f"{t1:.3f}", "step": f"{int(step_s)}s"})
    client: _Opener = opener or url_request.build_opener(url_request.ProxyHandler({}), _NoRedirect())
    try:
        with client.open(url_request.Request(f"{vm_url.rstrip('/')}/api/v1/query_range?{qs}"), timeout=timeout_s) as resp:  # noqa: S310
            raw = resp.read(_MAX_VM_BYTES + 1) if getattr(resp, "status", _HTTP_OK) == _HTTP_OK else b""
        payload = json.loads(raw.decode("utf-8")) if raw and len(raw) <= _MAX_VM_BYTES else None
    except (OSError, url_error.URLError, HTTPException, ValueError, UnicodeDecodeError) as exc:
        if isinstance(exc, url_error.HTTPError):
            exc.close()
        return None
    data = payload.get("data") if isinstance(payload, dict) and payload.get("status") == "success" else None
    whs = [wh for s in (data.get("result") if isinstance(data, dict) and isinstance(data.get("result"), list) else ()) if isinstance(s, dict) and (wh := _integrate_wh(s.get("values"), t1 - t0)) is not None]
    return round(sum(whs), 4) if whs else None


def _resolve_cost(cost_usd: float | None, energy_wh: float | None, kwh_price: float, currency: str) -> tuple[float | None, str | None]:
    if cost_usd is not None and cost_usd > 0.0:
        return round(cost_usd, 6), "USD"
    return (round(energy_wh / _W_PER_KW * kwh_price, 6), curr) if (curr := currency.strip()) and energy_wh is not None and energy_wh >= 0.0 and math.isfinite(kwh_price) and kwh_price > 0.0 else (None, None)


def _group_telemetry(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    iters, toks = [int(v) for p in profiles if (v := _num(p.get("_iters"))) is not None], [int(v) for p in profiles if (v := _num(p.get("total_tokens"))) is not None]
    whs, usds = [v for p in profiles if (v := _num(p.get("energy_wh"))) is not None], [v for p in profiles if (v := _num(p.get("cost_usd"))) is not None]
    costs = [(v, str(p["cost_currency"])) for p in profiles if (v := _num(p.get("cost"))) is not None and p.get("cost_currency")]
    currs = {c for _, c in costs}
    c_tot, c_cur = (round(sum(v for v, _ in costs), 6), next(iter(currs))) if len(currs) == 1 else (None, None)
    return {"mean_iterations": round(sum(iters) / len(iters), 2) if iters else None, "total_tokens": sum(toks) if toks else None, "mean_tokens": round(sum(toks) / len(toks), 1) if toks else None, "energy_wh_total": round(sum(whs), 4) if whs else None, "cost_usd_total": round(sum(usds), 6) if usds else None, "cost_total": c_tot, "cost_currency": c_cur}


def _read_iter_metas(eval_path: Path) -> dict[int, dict[str, Any]]:
    return {int(s): m for p in sorted(eval_path.parent.glob("iter-*/metadata.json")) if (s := p.parent.name.removeprefix("iter-")).isdigit() and (m := _read_json(p)) is not None}


def _clean_ver(val: object) -> str | None:
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned and cleaned != "unrecorded":
            return cleaned
    return None


def resolve_server_version(
    explicit: object,
    *,
    keys: tuple[str, ...],
    server_version_by_key: Mapping[str, str] | None = None,
    default_server_version: str | None = None,
) -> str:
    """Resolve server_version from an explicit string, ordered key map, or default."""
    if (found := _clean_ver(explicit)) is not None:
        return found
    if server_version_by_key:
        for key in keys:
            if key and (mapped := _clean_ver(server_version_by_key.get(key))) is not None:
                return mapped
    return _clean_ver(default_server_version) or "unrecorded"


def load_records(root: Path) -> list[tuple[Path, dict[str, Any]]]:
    records: list[tuple[Path, dict[str, Any]]] = []
    stop_dir = root.resolve()
    ckpt_cache: dict[Path, dict[str, Any] | None] = {}
    for path in sorted(root.rglob("eval.json")):
        doc = _read_json(path)
        if doc is None or not isinstance(doc.get("score_profile"), dict):
            continue
        top, imetas = _read_json(path.parent / "metadata.json"), _read_iter_metas(path)
        ordered = [imetas[k] for k in sorted(imetas)]
        if first := (top or (ordered[0] if ordered else None)):
            doc["model"], doc["prompt_sha256"] = doc.get("model") or first.get("model") or first.get("served_model"), doc.get("prompt_sha256") or first.get("prompt_sha256")
        starts, ends = [m["started_utc"] for m in ordered if m.get("started_utc")], [m["finished_utc"] for m in ordered if m.get("finished_utc")]
        doc["started_utc"] = doc.get("started_utc") or (top or {}).get("started_utc") or (starts[0] if starts else None)
        doc["finished_utc"] = doc.get("finished_utc") or (top or {}).get("finished_utc") or (ends[-1] if ends else None)
        for key, is_float in (("total_tokens", False), ("turns", False), ("cost_usd", True)):
            if doc.get(key) is None and (val := sum(v) if (v := [x for m in ordered if (x := _num(m.get(key))) is not None]) else _num((top or {}).get(key))) is not None:
                doc[key] = round(val, 6) if is_float else int(val)
        ver = _clean_ver(doc.get("server_version")) or _clean_ver((top or {}).get("server_version"))
        if ver is None:
            resolved_parent = path.parent.resolve()
            for cur in (resolved_parent, *resolved_parent.parents):
                if not cur.is_relative_to(stop_dir):
                    break
                ckpt_path = cur / "checkpoint.json"
                ckpt = ckpt_cache[ckpt_path] if ckpt_path in ckpt_cache else ckpt_cache.setdefault(ckpt_path, _read_json(ckpt_path))
                if ckpt is not None and (
                    ver := next(
                        (
                            cv
                            for val in (
                                *(
                                    m_entry.get(f, {}).get("version")
                                    for m_entry in (ckpt.get("models", {}).get(doc.get("model")) if isinstance(ckpt.get("models"), dict) and isinstance(doc.get("model"), str) else None,)
                                    if isinstance(m_entry, dict)
                                    for f in ("fleet_before", "fleet_loaded")
                                    if isinstance(m_entry.get(f), dict)
                                ),
                                *(ckpt.get(f, {}).get("version") for f in ("fleet_before", "fleet_final") if isinstance(ckpt.get(f), dict)),
                                ckpt.get("server_version"),
                            )
                            if (cv := _clean_ver(val)) is not None
                        ),
                        None,
                    )
                ) is not None:
                    break
        doc.update({"server_version": ver} if ver is not None else {})
        records.append((path, doc))
    return records


def classify_suite(doc: dict[str, Any], profile: dict[str, Any], path: Path) -> str:
    task = str(doc.get("task") or path.parent.name)
    task_kind = str(profile.get("task_kind") or doc.get("kind") or "task")
    if task_kind == "polyglot":
        return "polyglot"
    if task_kind.startswith("workbench"):
        return "workbench"
    if task_kind == "bench" or "/spec/" in str(path):
        return "ocaml" if "ocaml" in task else "specialized"
    if task_kind in {"coding", "replay"}:
        if "csharp" in task:
            return "csharp"
        return task_kind
    if task_kind == "approval":
        return "approval"
    return task_kind


def _collect_packed_runs(
    records: list[tuple[Path, dict[str, Any]]],
) -> dict[tuple[str, str], list[tuple[str, float, float]]]:
    packed_by_run: dict[tuple[str, str], list[tuple[str, float, float]]] = {}
    for _path, doc in records:
        if str(doc.get("execution_mode") or "unrecorded") != "packed":
            continue
        t0, t1 = _parse_utc_ts(doc.get("started_utc")), _parse_utc_ts(doc.get("finished_utc"))
        if t0 is not None and t1 is not None and t1 > t0:
            run_key = (str(doc.get("host") or "unrecorded"), str(doc.get("run_id") or "unrecorded"))
            packed_by_run.setdefault(run_key, []).append((str(doc.get("model") or "unknown"), t0, t1))
    return packed_by_run


def _resolve_record_energy(
    doc: dict[str, Any],
    *,
    model: str,
    host: str,
    execution_mode: str,
    run_id: str,
    host_lookups: dict[str, Callable[[str | None, str | None], float | None]],
    default_lookup: Callable[[str | None, str | None], float | None] | None,
    host_filter: str | None,
    packed_by_run: dict[tuple[str, str], list[tuple[str, float, float]]],
) -> float | None:
    t_wh = _num(doc.get("energy_wh"))
    model_lookup = host_lookups.get(f"{host}/{model}") or host_lookups.get(model)
    shared_lookup = host_lookups.get(host) or (
        default_lookup if (host_filter is None or host == host_filter) else None
    )
    rec_lookup = model_lookup or shared_lookup
    if t_wh is None and rec_lookup is not None:
        t_wh = _num(rec_lookup(doc.get("started_utc"), doc.get("finished_utc")))
        if t_wh is not None and execution_mode == "packed" and model_lookup is None:
            t0, t1 = _parse_utc_ts(doc.get("started_utc")), _parse_utc_ts(doc.get("finished_utc"))
            overlapping = (
                {m for m, s, e in packed_by_run.get((host, run_id), ()) if s < t1 and e > t0}
                if t0 is not None and t1 is not None and t1 > t0
                else set()
            )
            t_wh = round(t_wh / max(1, len(overlapping)), 4)
    return t_wh


def _append_iteration_points(
    points: list[dict[str, Any]],
    *,
    path: Path,
    doc: dict[str, Any],
    profile: dict[str, Any],
    key: tuple[str, str, str, str, str, str],
    workflow: str,
    iters: list[dict[str, Any]],
    imetas: dict[int, dict[str, Any]],
    t_tok: int | None,
    t_trn: int | None,
    t_usd: float | None,
    t_wh: float | None,
    kwh_price: float,
    currency: str,
) -> None:
    model, mode, suite, host, execution_mode, server_version = key
    c_tok = c_trn = c_usd = None
    for iteration in iters:
        is_final, ino = bool(iteration.get("is_final")), int(v) if (v := _num(iteration.get("iter"))) is not None else None
        if im := (imetas.get(ino) if ino is not None else None):
            c_tok = (c_tok or 0) + int(v) if (v := _num(im.get("total_tokens"))) is not None else c_tok
            c_trn = (c_trn or 0) + int(v) if (v := _num(im.get("turns"))) is not None else c_trn
            c_usd = round((c_usd or 0.0) + v, 6) if (v := _num(im.get("cost_usd"))) is not None else c_usd
        p_usd, p_wh = (c_usd if c_usd is not None else (t_usd if is_final else None)), (t_wh if is_final else None)
        p_cost, p_curr = _resolve_cost(p_usd, p_wh, kwh_price, currency)
        points.append(
            {
                "model": model,
                "mode": mode,
                "suite": suite,
                "kind": suite,
                "workflow": workflow,
                "host": host,
                "execution_mode": execution_mode,
                "server_version": server_version,
                "run_id": doc.get("run_id") or "unrecorded",
                "task": profile.get("task"),
                "iteration": iteration.get("iter"),
                "x_seconds": iteration.get("cumulative_elapsed_s"),
                "y_score": iteration.get("acceptance"),
                "timing_valid": bool(iteration.get("timing_valid", False)),
                "outcome": iteration.get("outcome"),
                "pass": bool(iteration.get("pass")),
                "integrity_ok": iteration.get("integrity_ok"),
                "is_final": is_final,
                "right_censored": bool(profile.get("right_censored")),
                "valid": bool(profile.get("valid")),
                "fixture_version": doc.get("fixture_version"),
                "prompt_sha256": doc.get("prompt_sha256"),
                "total_tokens": c_tok if c_tok is not None else (t_tok if is_final else None),
                "turns": c_trn if c_trn is not None else (t_trn if is_final else None),
                "energy_wh": p_wh,
                "cost_usd": p_usd,
                "cost": p_cost,
                "cost_currency": p_curr,
                "evidence": str(path),
            },
        )


def _seed_planned_groups(
    groups: dict[tuple[str, str, str, str, str, str], list[dict[str, Any]]],
    planned: dict[tuple[str, ...], int] | None,
) -> None:
    existing_prefixes = {gkey[:_PLANNED_LEN_5] for gkey in groups}
    for planned_key in sorted(planned or {}):
        if len(planned_key) == _PLANNED_LEN_6:
            gkey = (
                planned_key[0],
                planned_key[1],
                planned_key[2],
                planned_key[3],
                planned_key[4],
                planned_key[5],
            )
            groups.setdefault(gkey, [])
            continue
        if len(planned_key) == _PLANNED_LEN_5:
            prefix = (
                planned_key[0],
                planned_key[1],
                planned_key[2],
                planned_key[3],
                planned_key[4],
            )
        elif len(planned_key) == _PLANNED_LEN_4:
            prefix = (
                planned_key[0],
                planned_key[1],
                planned_key[2],
                planned_key[3],
                "unrecorded",
            )
        elif len(planned_key) == _PLANNED_LEN_3:
            prefix = (
                planned_key[0],
                planned_key[1],
                planned_key[2],
                "unrecorded",
                "unrecorded",
            )
        else:
            continue
        if prefix not in existing_prefixes:
            groups.setdefault((*prefix, "unrecorded"), [])


def summarize(
    records: list[tuple[Path, dict[str, Any]]],
    *,
    planned: dict[tuple[str, ...], int] | None = None,
    vm_url: str | None = None, vm_query: str = DEFAULT_VM_QUERY, vm_step_s: int = 15,
    kwh_price: float = DEFAULT_KWH_PRICE, currency: str = DEFAULT_CURRENCY,
    power_series: Path | None = None, power_host: str | None = None,
    power_series_by_host: Mapping[str, Path] | None = None,
    server_version_by_key: Mapping[str, str] | None = None,
    default_server_version: str | None = None,
    energy_lookup: Callable[[str | None, str | None], float | None] | None = None,
) -> dict[str, Any]:
    groups: dict[tuple[str, str, str, str, str, str], list[dict[str, Any]]] = {}
    points: list[dict[str, Any]] = []
    default_lookup = energy_lookup or (
        load_power_series_lookup(power_series)
        if power_series is not None
        else ((lambda s, e: query_vm_energy_wh(vm_url, vm_query, s, e, step_s=vm_step_s)) if vm_url else None)
    )
    host_lookups = {
        h.strip(): load_power_series_lookup(p)
        for h, p in (power_series_by_host or {}).items()
        if h.strip()
    }
    host_filter = (power_host or "").strip() or None
    packed_by_run = _collect_packed_runs(records) if (default_lookup is not None or host_lookups) else {}
    for path, doc in records:
        profile = dict(doc["score_profile"])
        profile["task"] = doc.get("task") or path.parent.name
        profile["evidence"] = str(path)
        profile["outcome"] = doc.get("outcome", profile.get("outcome"))
        suite = classify_suite(doc, profile, path)
        workflow = workflow_for_suite(suite)
        model = str(doc.get("model") or "unknown")
        host = str(doc.get("host") or "unrecorded")
        execution_mode = str(doc.get("execution_mode") or "unrecorded")
        run_id = str(doc.get("run_id") or "unrecorded")
        server_version = resolve_server_version(
            doc.get("server_version"),
            keys=(run_id, f"{host}/{model}", model, host),
            server_version_by_key=server_version_by_key,
            default_server_version=default_server_version,
        )
        key = (
            model,
            str(doc.get("mode") or doc.get("variant") or "default"),
            suite,
            host,
            execution_mode,
            server_version,
        )
        iters, imetas = [it for it in (profile.get("iterations") or []) if isinstance(it, dict)], _read_iter_metas(path)
        t_tok, t_trn = (int(v) if (v := _num(doc.get(k))) is not None else None for k in ("total_tokens", "turns"))
        t_usd = _num(doc.get("cost_usd"))
        t_wh = _resolve_record_energy(
            doc,
            model=model,
            host=host,
            execution_mode=execution_mode,
            run_id=run_id,
            host_lookups=host_lookups,
            default_lookup=default_lookup,
            host_filter=host_filter,
            packed_by_run=packed_by_run,
        )
        t_cost, t_curr = _resolve_cost(t_usd, t_wh, kwh_price, currency)
        profile.update(workflow=workflow, _iters=len(iters) or profile.get("attempt_count"), total_tokens=t_tok, turns=t_trn, energy_wh=t_wh, cost_usd=t_usd, cost=t_cost, cost_currency=t_curr)
        groups.setdefault(key, []).append(profile)
        _append_iteration_points(
            points,
            path=path,
            doc=doc,
            profile=profile,
            key=key,
            workflow=workflow,
            iters=iters,
            imetas=imetas,
            t_tok=t_tok,
            t_trn=t_trn,
            t_usd=t_usd,
            t_wh=t_wh,
            kwh_price=kwh_price,
            currency=currency,
        )
    _seed_planned_groups(groups, planned)
    output = []
    for (model, mode, suite, host, execution_mode, server_version), profiles in sorted(groups.items()):
        planned_count = None
        if planned:
            for candidate in (
                (model, mode, suite, host, execution_mode, server_version),
                (model, mode, suite, host, execution_mode),
                (model, mode, suite, host),
                (model, mode, suite),
            ):
                if candidate in planned:
                    planned_count = planned[candidate]
                    break
        aggregate = scoring.aggregate_profiles(
            profiles,
            planned_tasks=planned_count if planned_count is not None else len(profiles),
        )
        output.append(
            {
                "model": model,
                "mode": mode,
                "suite": suite,
                "kind": suite,
                "workflow": workflow_for_suite(suite),
                "host": host,
                "execution_mode": execution_mode,
                "server_version": server_version,
                "flat_score": aggregate.get("overall_score"),
                "strict_pass_rate": aggregate.get("strict_pass_rate"),
                **_group_telemetry(profiles),
                "aggregate": aggregate,
                "tasks": [
                    {
                        "task": profile.get("task"),
                        "workflow": profile.get("workflow") or workflow_for_suite(suite),
                        "outcome": profile.get("outcome"),
                        "iterations": profile.get("_iters"), "turns": profile.get("turns"), "total_tokens": profile.get("total_tokens"),
                        "energy_wh": profile.get("energy_wh"), "cost_usd": profile.get("cost_usd"), "cost": profile.get("cost"), "cost_currency": profile.get("cost_currency"),
                        "delivered_acceptance": profile.get("delivered_acceptance"),
                        "best_partial_acceptance": profile.get(
                            "best_partial_acceptance",
                        ),
                        "acceptance_at_1": profile.get("acceptance_at_1"),
                        "pass_at_1": profile.get("pass_at_1"),
                        "pass_at_n": profile.get("pass_at_n"),
                        "repair_cycles": profile.get("repair_cycles"),
                        "repair_efficiency": profile.get("repair_efficiency"),
                        "review_efficiency": profile.get("review_efficiency"),
                        "delivery_time_s": profile.get("delivery_time_s"),
                        "time_to_full_pass_s": profile.get("time_to_full_pass_s"),
                        "right_censored": profile.get("right_censored"),
                        "valid": profile.get("valid"),
                        "evidence": profile.get("evidence"),
                    }
                    for profile in sorted(
                        profiles, key=lambda item: str(item.get("task") or ""),
                    )
                ],
            },
        )
    return {"groups": output, "points": points}


def load_planned(path: Path | None) -> dict[tuple[str, ...], int] | None:
    if path is None:
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    raw = doc.get("planned_groups") if isinstance(doc, dict) else None
    if not isinstance(raw, dict):
        return None
    out: dict[tuple[str, ...], int] = {}
    for key, value in raw.items():
        parts = tuple(str(part) for part in key.split("|"))
        if len(parts) not in (3, 4, 5, _PLANNED_LEN_6):
            continue
        out[parts] = int(value)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--planned-manifest", type=Path)
    add_vm_cli_args(parser)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    validate_cli_options(parser, args)
    records = load_records(args.root)
    summary = summarize(
        records,
        planned=load_planned(args.planned_manifest),
        **vm_kwargs_from_args(args),
    )
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    for group in summary["groups"]:
        aggregate = group["aggregate"]
        print(
            f"== {group['model']} [{group['suite']}/{group['mode']}] "
            f"host={group['host']} execution_mode={group['execution_mode']} "
            f"flat_score={group['flat_score']} "
            f"strict_pass_rate={group['strict_pass_rate']} "
            f"valid={aggregate['valid_tasks']}/{aggregate['planned_tasks']} "
            f"coverage={aggregate['coverage']}",
        )
        for task in group["tasks"]:
            print(
                f"   - {task['task']}: outcome={task['outcome']} "
                f"score={task['delivered_acceptance']} "
                f"best={task['best_partial_acceptance']} "
                f"pass@N={task['pass_at_n']} "
                f"repair_cycles={task['repair_cycles']} "
                f"wall={task['delivery_time_s']}s valid={task['valid']}",
            )
    print(f"scatter_points={len(summary['points'])}")
    if not summary["groups"]:
        print("no scored eval.json records found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
