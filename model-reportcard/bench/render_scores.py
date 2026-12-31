"""Render flat-score and score-vs-time scatter SVGs from scored eval records."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

try:
    from . import summarize_scores
except ImportError:
    import summarize_scores

_LOG_SCALE_THRESHOLD_S = 900.0
_INT_LABEL_THRESHOLD_S = 10.0

COLORS = [
    "#1f77b4",
    "#d62728",
    "#2ca02c",
    "#9467bd",
    "#ff7f0e",
    "#17becf",
    "#8c564b",
    "#e377c2",
]


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def render_scatter(points: list[dict[str, Any]], path: Path) -> None:
    width, height = 920, 620
    left, right, top, bottom = 80, 230, 50, 80
    plot_w = width - left - right
    plot_h = height - top - bottom
    valid_points = [
        point
        for point in points
        if isinstance(point.get("x_seconds"), (int, float))
        and isinstance(point.get("y_score"), (int, float))
        and point.get("valid", True)
    ]
    max_x = max((float(p["x_seconds"]) for p in valid_points), default=1.0)
    use_log = max_x > _LOG_SCALE_THRESHOLD_S
    x_max = math.log1p(max_x) if use_log else max(max_x, 1.0)
    models = sorted({str(p["model"]) for p in points})
    color_for = {
        model: COLORS[index % len(COLORS)] for index, model in enumerate(models)
    }

    def sx(x: float) -> float:
        scaled = math.log1p(max(0.0, x)) if use_log else max(0.0, x)
        return left + plot_w * (scaled / x_max if x_max > 0 else 0.0)

    def sy(y: float) -> float:
        return top + plot_h * (1.0 - max(0.0, min(100.0, y)) / 100.0)

    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">'
        ),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        (
            "<style>text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#222}"
            ".tick{font-size:12px}.label{font-size:13px}.title{font-size:18px;font-weight:bold}"
            "</style>"
        ),
        f'<text x="{left}" y="28" class="title">Score vs cumulative task time (iterations)</text>',
    ]
    for score in range(0, 101, 20):
        y = sy(float(score))
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}" '
            'stroke="#e5e5e5"/>',
        )
        parts.append(
            f'<text x="{left - 10}" y="{y + 4:.1f}" text-anchor="end" class="tick">{score}</text>',
        )
    ticks = 5
    for index in range(ticks + 1):
        fraction = index / ticks
        x_val = math.expm1(x_max * fraction) if use_log else x_max * fraction
        x = left + plot_w * fraction
        label = f"{x_val:.0f}s" if x_val >= _INT_LABEL_THRESHOLD_S else f"{x_val:.1f}s"
        parts.append(
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + plot_h}" '
            'stroke="#f0f0f0"/>',
        )
        parts.append(
            f'<text x="{x:.1f}" y="{top + plot_h + 22}" text-anchor="middle" '
            f'class="tick">{label}</text>',
        )
    parts.append(
        f'<line x1="{left}" y1="{top + plot_h}" x2="{left + plot_w}" y2="{top + plot_h}" '
        'stroke="#444"/>',
    )
    parts.append(
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}" stroke="#444"/>',
    )
    parts.append(
        f'<text x="{left + plot_w / 2:.1f}" y="{height - 24}" text-anchor="middle" '
        f'class="label">cumulative task seconds{" (log scale)" if use_log else ""}</text>',
    )
    parts.append(
        f'<text x="22" y="{top + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 22 {top + plot_h / 2:.1f})" class="label">'
        "overall score (0-100 requirement progress)</text>",
    )
    # Trajectory lines per model/task/mode.
    series: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for point in valid_points:
        key = (
            str(point["model"]),
            str(point["mode"]),
            str(point.get("suite", point.get("kind"))),
            str(point.get("host") or "unrecorded"),
            str(point.get("execution_mode") or "unrecorded"),
            str(point.get("server_version") or "unrecorded"),
            str(point.get("run_id") or "unrecorded"),
            str(point.get("fixture_version") or ""),
            str(point.get("prompt_sha256") or ""),
            str(point["task"]),
        )
        series.setdefault(key, []).append(point)
    for key, series_points in series.items():
        ordered = sorted(series_points, key=lambda p: p.get("iteration") or 0)
        if len(ordered) > 1:
            coords = " ".join(
                f"{sx(float(p['x_seconds'])):.1f},{sy(float(p['y_score'])):.1f}"
                for p in ordered
            )
            parts.append(
                f'<polyline points="{coords}" fill="none" '
                f'stroke="{color_for[key[0]]}" stroke-opacity="0.35" stroke-width="1.5"/>',
            )
    for point in valid_points:
        x = sx(float(point["x_seconds"]))
        y = sy(float(point["y_score"]))
        color = color_for[str(point["model"])]
        fill = color if point.get("is_final") and point.get("pass") else "#ffffff"
        stroke = "#b00020" if not point.get("integrity_ok", True) else color
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="2"><title>{point.get("model")} | {point.get("task")} '
            f"iter {point.get('iteration')} | score {point.get('y_score')} | "
            f"{point.get('x_seconds')}s | {point.get('outcome')}</title></circle>",
        )
    # Legend.
    lx = left + plot_w + 24
    parts.append(f'<text x="{lx}" y="{top + 6}" class="label">model</text>')
    for index, model in enumerate(models):
        ly = top + 26 + index * 22
        parts.append(
            f'<circle cx="{lx + 8}" cy="{ly}" r="5" fill="{color_for[model]}"/>',
        )
        parts.append(f'<text x="{lx + 20}" y="{ly + 4}" class="tick">{model}</text>')
    ly = top + 26 + len(models) * 22 + 16
    parts.append(
        f'<text x="{lx}" y="{ly}" class="tick">filled = final full pass</text>',
    )
    parts.append(
        f'<text x="{lx}" y="{ly + 18}" class="tick">open = partial/final fail</text>',
    )
    parts.append(
        f'<text x="{lx}" y="{ly + 36}" class="tick">red = integrity failure</text>',
    )
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def render_flat(groups: list[dict[str, Any]], path: Path) -> None:
    width = 920
    row_h = 34
    height = max(150, 80 + row_h * max(1, len(groups)))
    left, right = 300, 80
    bar_w = width - left - right
    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">'
        ),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        (
            "<style>text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#222}"
            ".tick{font-size:12px}.title{font-size:18px;font-weight:bold}</style>"
        ),
        '<text x="30" y="30" class="title">Flat scores (mean delivered requirement progress)</text>',
    ]
    for index, group in enumerate(groups):
        y = 60 + index * row_h
        score = group.get("flat_score")
        value = float(score) if isinstance(score, (int, float)) else 0.0
        label = (
            f"{group['model']} [{group.get('suite', group['kind'])}/"
            f"{group['mode']}] {group.get('host', '')}/"
            f"{group.get('execution_mode', '')}"
        )
        parts.append(f'<text x="24" y="{y + 14}" class="tick">{label[:46]}</text>')
        parts.append(
            f'<rect x="{left}" y="{y}" width="{bar_w}" height="18" fill="#efefef"/>',
        )
        parts.append(
            f'<rect x="{left}" y="{y}" width="{max(0.0, min(100.0, value)) / 100 * bar_w:.1f}" '
            'height="18" fill="#2f6fed"/>',
        )
        strict = group.get("strict_pass_rate")
        strict_text = f" strict={strict}" if strict is not None else ""
        score_text = f"{value:.2f}" if isinstance(score, (int, float)) else "N/A"
        parts.append(
            f'<text x="{left + bar_w + 8}" y="{y + 14}" class="tick">'
            f"{score_text}{strict_text}</text>",
        )
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


_BB_C1, _BB_C2, _BB_C4, _BB_C8, _BB_PP_32K, _BB_PP_128K = 1, 2, 4, 8, 32000, 128000


def _finite_float(val: object) -> float | None:
    if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val):
        return float(val)
    return None


def _pos_int(val: object) -> int | None:
    if not isinstance(val, bool) and isinstance(val, int) and val > 0:
        return val
    return None


def _median_or_none(raw: object) -> float | None:
    if not isinstance(raw, list):
        return None
    vals = [v for item in raw if (v := _finite_float(item)) is not None]
    return round(statistics.median(vals), 2) if vals else None


def load_betterbench_summaries(
    root: Path,
    *,
    server_version_by_key: Mapping[str, str] | None = None,
    default_server_version: str | None = None,
) -> list[dict[str, Any]]:
    """Scan a directory for BetterBench results.json files and return compact summaries."""
    if not root.exists():
        return []
    summaries: list[dict[str, Any]] = []
    for path in sorted(root.rglob("results.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(doc, dict):
            continue
        raw_conc, raw_pref = doc.get("concurrency"), doc.get("prefill")
        by_lvl: dict[int, dict[str, Any]] = {}
        for item in raw_conc if isinstance(raw_conc, list) else ():
            if (
                isinstance(item, dict)
                and (level := _pos_int(item.get("level"))) is not None
                and (agg := _finite_float(item.get("aggregate_tps"))) is not None
            ):
                per = per_raw if (per_raw := _finite_float(item.get("per_stream_tps"))) is not None else agg / level
                ok_raw, req_raw = item.get("ok"), item.get("requests")
                by_lvl[level] = {
                    "level": level,
                    "ok": ok_raw if not isinstance(ok_raw, bool) and isinstance(ok_raw, int) else 0,
                    "requests": req_raw if not isinstance(req_raw, bool) and isinstance(req_raw, int) else 0,
                    "aggregate_tps": round(agg, 2),
                    "per_stream_tps": round(per, 2),
                    "ttft_p50_ms": _median_or_none(item.get("ttft_ms")),
                    "decode_p50_tps": _median_or_none(item.get("decode_tps")),
                }
        by_dep: dict[int, dict[str, Any]] = {
            depth: {
                "depth": depth,
                "pp_p50_tps": _median_or_none(item.get("pp_tps")),
                "ttft_p50_ms": _median_or_none(item.get("ttft_ms")),
            }
            for item in (raw_pref if isinstance(raw_pref, list) else ())
            if isinstance(item, dict) and (depth := _pos_int(item.get("target_depth")) or _pos_int(item.get("depth"))) is not None
        }
        if not by_lvl and not by_dep:
            continue
        conc_rows = [by_lvl[k] for k in sorted(by_lvl)]
        pref_rows = [by_dep[k] for k in sorted(by_dep)]
        env = doc.get("env") if isinstance(doc.get("env"), dict) else {}
        notes = doc.get("notes") if isinstance(doc.get("notes"), dict) else (env.get("notes") if isinstance(env.get("notes"), dict) else {})
        label = path.parent.name
        model = str(env.get("model") or label)
        host = str(notes.get("host") or env.get("host") or "unknown")
        explicit_ver = next(
            (
                v.strip()
                for v in (
                    notes.get("server_version"),
                    notes.get("radiance_version"),
                    notes.get("version"),
                    env.get("server_version"),
                )
                if isinstance(v, str) and v.strip() and v.strip() != "unrecorded"
            ),
            None,
        )
        server_version = summarize_scores.resolve_server_version(
            explicit_ver,
            keys=(label, f"{host}/{model}", model, host),
            server_version_by_key=server_version_by_key,
            default_server_version=default_server_version,
        )
        summaries.append(
            {
                "label": label,
                "model": model,
                "host": host,
                "server_version": server_version,
                "shape": str(notes.get("shape") or ""),
                "mode": str(notes.get("mode") or ""),
                "cards": str(notes.get("cards") or ""),
                "max_model_len": _pos_int(env.get("max_model_len")),
                "concurrency": conc_rows,
                "prefill": pref_rows,
                "c1_tps": by_lvl[_BB_C1]["aggregate_tps"] if _BB_C1 in by_lvl else None,
                "c2_tps": by_lvl[_BB_C2]["aggregate_tps"] if _BB_C2 in by_lvl else None,
                "c4_tps": by_lvl[_BB_C4]["aggregate_tps"] if _BB_C4 in by_lvl else None,
                "c8_tps": by_lvl[_BB_C8]["aggregate_tps"] if _BB_C8 in by_lvl else None,
                "c8_ttft_ms": by_lvl[_BB_C8]["ttft_p50_ms"] if _BB_C8 in by_lvl else None,
                "pp32k_tps": by_dep[_BB_PP_32K]["pp_p50_tps"] if _BB_PP_32K in by_dep else None,
                "pp128k_tps": by_dep[_BB_PP_128K]["pp_p50_tps"] if _BB_PP_128K in by_dep else None,
            },
        )
    return summaries


def load_kv_capacity(
    path: Path,
    *,
    server_version_by_key: Mapping[str, str] | None = None,
    default_server_version: str | None = None,
) -> list[dict[str, Any]]:
    """Load KV-cache concurrency/context capacity entries from a JSON file."""
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    raw_items = doc if isinstance(doc, list) else (doc.get("models") if isinstance(doc, dict) and isinstance(doc.get("models"), list) else [])
    entries: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        model = item.get("model").strip() if isinstance(item.get("model"), str) else ""
        kv_max_tokens = _pos_int(item.get("kv_max_tokens"))
        max_num_seqs = _pos_int(item.get("max_num_seqs"))
        if not model or kv_max_tokens is None or max_num_seqs is None:
            continue
        host = item.get("host").strip() if isinstance(item.get("host"), str) and item.get("host").strip() else "unknown"
        shape = item.get("shape").strip() if isinstance(item.get("shape"), str) else ""
        label = item.get("label").strip() if isinstance(item.get("label"), str) else ""
        kv_dtype = item.get("kv_dtype").strip() if isinstance(item.get("kv_dtype"), str) else ""
        entries.append(
            {
                "model": model,
                "host": host,
                "shape": shape,
                "server_version": summarize_scores.resolve_server_version(
                    item.get("server_version"),
                    keys=(label, f"{host}/{model}", model, host),
                    server_version_by_key=server_version_by_key,
                    default_server_version=default_server_version,
                ),
                "kv_max_tokens": kv_max_tokens,
                "kv_max_bytes": _pos_int(item.get("kv_max_bytes")),
                "max_num_seqs": max_num_seqs,
                "max_model_len": _pos_int(item.get("max_model_len")),
                "kv_dtype": kv_dtype,
            },
        )
    return entries


_SENSITIVE_KEYS = frozenset(
    {"source_path", "path", "evidence", "endpoint", "base_url", "url", "local_host", "hostname", "ip", "file"},
)
_SAFE_FLEET_KEYS = frozenset({"label", "gpus", "vram_gb", "hw_cost", "paid_off", "notes"})
_SAFE_MODEL_META_KEYS = frozenset({"family", "params", "quant", "notes", "tags"})
_PATH_PREFIXES = (
    "/",
    "file://",
    "http://127.",
    "http://localhost",
    "http://192.168.",
    "http://10.",
    "https://127.",
    "https://localhost",
)
_DEFAULT_PUBLIC_FLEET_HOSTS = frozenset({"radiance", "strata", "basalt"})
_PUBLIC_FLEET_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$")
_SCRUB_PATTERNS = (
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"file://\S+", re.IGNORECASE),
    re.compile(r"\bBearer\s+\S+", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9._-])/(?:home|Users|tmp|var|etc|opt|mnt|srv)/\S+"),
    re.compile(r"\b[A-Za-z]:\\\S+"),
    re.compile(r"\[[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*(?:%[^\]]+)?\](?::\d+)?"),
    re.compile(
        r"(?<![A-Za-z0-9_:])(?:(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*)::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*(?:\.\d{1,3}){0,3})?|::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*(?:\.\d{1,3}){0,3}))(?:%[A-Za-z0-9_.-]+)?(?![A-Za-z0-9_:])",
    ),
    re.compile(
        r"(?<![A-Za-z0-9_:])(?:[0-9A-Fa-f]{1,4}:){3,7}[0-9A-Fa-f]{1,4}(?:\.\d{1,3}){0,3}(?:%[A-Za-z0-9_.-]+)?(?![A-Za-z0-9_:])",
    ),
    re.compile(
        r"\b(?:10(?:\.\d{1,3}){3}|127(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?::\d+)?\b",
    ),
    re.compile(
        r"\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:lan|local|internal|home\.arpa|animus\.design)(?::\d+)?\b",
        re.IGNORECASE,
    ),
)


def _redact_task_pattern(redact_tasks: Mapping[str, str] | None) -> re.Pattern[str] | None:
    if not redact_tasks:
        return None
    ordered = sorted(redact_tasks, key=len, reverse=True)
    return re.compile("|".join(re.escape(old) for old in ordered))


def _sanitize_free_text(
    text: str,
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> str:
    out = text
    if scrub_secrets:
        for pat in _SCRUB_PATTERNS:
            out = pat.sub("[redacted]", out)
        if extra_scrub_pattern is not None:
            out = extra_scrub_pattern.sub("[redacted]", out)
    if redact_pattern is not None:
        out = redact_pattern.sub(lambda m: redact_tasks[m.group(0)], out)
    return out


def _scrub_dict(
    mapping: dict[Any, Any],
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> dict[Any, Any]:
    out: dict[Any, Any] = {}
    for k, v in mapping.items():
        clean_k: object = k
        if isinstance(k, str):
            stripped = k.strip()
            if scrub_secrets and (
                stripped.lower() in _SENSITIVE_KEYS or stripped.startswith(_PATH_PREFIXES)
            ):
                continue
            clean_k = _sanitize_free_text(
                k,
                scrub_secrets=scrub_secrets,
                redact_pattern=redact_pattern,
                redact_tasks=redact_tasks,
                extra_scrub_pattern=extra_scrub_pattern,
            )
            if scrub_secrets and "[redacted]" in clean_k:
                continue
        out[clean_k] = _scrub_value(
            v,
            scrub_secrets=scrub_secrets,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
    return out


def _scrub_value(
    val: object,
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> object:
    if isinstance(val, str):
        return _sanitize_free_text(
            val,
            scrub_secrets=scrub_secrets,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
    if isinstance(val, list):
        return [
            _scrub_value(
                item,
                scrub_secrets=scrub_secrets,
                redact_pattern=redact_pattern,
                redact_tasks=redact_tasks,
                extra_scrub_pattern=extra_scrub_pattern,
            )
            for item in val
        ]
    if isinstance(val, dict):
        return _scrub_dict(
            val,
            scrub_secrets=scrub_secrets,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
    return val


def _clean_metadata_key(
    section: str,
    entry_key: object,
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    public_fleet_hosts: frozenset[str] = _DEFAULT_PUBLIC_FLEET_HOSTS,
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> str | None:
    if not isinstance(entry_key, str):
        return None
    clean_key = _sanitize_free_text(
        entry_key,
        scrub_secrets=scrub_secrets,
        redact_pattern=redact_pattern,
        redact_tasks=redact_tasks,
        extra_scrub_pattern=extra_scrub_pattern,
    )
    if not scrub_secrets:
        return clean_key
    if section == "fleet":
        norm = entry_key.strip().lower()
        ok = (
            norm not in _SENSITIVE_KEYS
            and norm in public_fleet_hosts
            and bool(_PUBLIC_FLEET_KEY_RE.match(entry_key))
            and clean_key == entry_key
        )
        return entry_key if ok else None
    bad_model = (
        "[redacted]" in clean_key
        or "/" in clean_key
        or "://" in clean_key
        or clean_key.strip().lower() in _SENSITIVE_KEYS
    )
    return None if bad_model else clean_key


def _validate_metadata_field(
    section: str,
    key: str,
    val: object,
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> tuple[bool, object]:
    if key in {"family", "params", "quant", "notes", "label"}:
        if not isinstance(val, str):
            return False, None
        return True, _sanitize_free_text(
            val.strip(),
            scrub_secrets=scrub_secrets,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
    if key == "tags":
        return (
            True,
            [
                _sanitize_free_text(
                    t.strip(),
                    scrub_secrets=scrub_secrets,
                    redact_pattern=redact_pattern,
                    redact_tasks=redact_tasks,
                    extra_scrub_pattern=extra_scrub_pattern,
                )
                for t in val
                if isinstance(t, str) and t.strip()
            ],
        ) if isinstance(val, list) else (False, None)
    if key == "gpus":
        if isinstance(val, str):
            return True, _sanitize_free_text(
                val.strip(),
                scrub_secrets=scrub_secrets,
                redact_pattern=redact_pattern,
                redact_tasks=redact_tasks,
                extra_scrub_pattern=extra_scrub_pattern,
            )
        return (True, val) if _finite_float(val) is not None else (False, None)
    if key in {"vram_gb", "hw_cost"}:
        return (True, val) if _finite_float(val) is not None else (False, None)
    if key == "paid_off":
        return (True, val) if isinstance(val, bool) else (False, None)
    if not scrub_secrets and section == "fleet":
        return True, _scrub_value(
            val,
            scrub_secrets=False,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
    return False, None


def _clean_metadata_entry(
    section: str,
    entry_val: dict[Any, Any],
    allowed: frozenset[str],
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> dict[str, Any]:
    cleaned_entry: dict[str, Any] = {}
    for k, v in entry_val.items():
        if not isinstance(k, str) or (scrub_secrets and k not in allowed):
            continue
        valid, clean_v = _validate_metadata_field(
            section,
            k,
            v,
            scrub_secrets=scrub_secrets,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )
        if valid:
            cleaned_entry[k] = clean_v
    return cleaned_entry


def _sanitize_metadata_in_place(
    model_metadata: dict[str, Any],
    *,
    scrub_secrets: bool,
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    public_fleet_hosts: frozenset[str] = _DEFAULT_PUBLIC_FLEET_HOSTS,
    extra_scrub_pattern: re.Pattern[str] | None = None,
) -> None:
    if scrub_secrets:
        for top_key in list(model_metadata):
            if top_key not in {"fleet", "models"}:
                model_metadata.pop(top_key, None)
    for section, allowed in (("fleet", _SAFE_FLEET_KEYS), ("models", _SAFE_MODEL_META_KEYS)):
        mapping = model_metadata.get(section)
        if not isinstance(mapping, dict):
            continue
        rebuilt: dict[str, Any] = {}
        for entry_key, entry_val in list(mapping.items()):
            clean_key = _clean_metadata_key(
                section,
                entry_key,
                scrub_secrets=scrub_secrets,
                redact_pattern=redact_pattern,
                redact_tasks=redact_tasks,
                public_fleet_hosts=public_fleet_hosts,
                extra_scrub_pattern=extra_scrub_pattern,
            )
            if clean_key is None or not isinstance(entry_val, dict):
                continue
            rebuilt[clean_key] = _clean_metadata_entry(
                section,
                entry_val,
                allowed,
                scrub_secrets=scrub_secrets,
                redact_pattern=redact_pattern,
                redact_tasks=redact_tasks,
                extra_scrub_pattern=extra_scrub_pattern,
            )
        mapping.clear()
        mapping.update(rebuilt)


def load_model_metadata(path: Path) -> dict[str, Any]:
    """Load optional fleet and per-model metadata JSON for the HTML dashboard."""
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(doc, dict):
        return {}
    fleet_raw = doc.get("fleet")
    fleet = {k: v for k, v in fleet_raw.items() if isinstance(k, str) and k not in _SENSITIVE_KEYS} if isinstance(fleet_raw, dict) else {}
    models_raw = doc.get("models")
    models_out: dict[str, dict[str, Any]] = {}
    if isinstance(models_raw, dict):
        for model_id, info in models_raw.items():
            if not isinstance(model_id, str) or not model_id.strip() or not isinstance(info, dict):
                continue
            tags_raw = info.get("tags")
            models_out[model_id.strip()] = {
                "family": info["family"].strip() if isinstance(info.get("family"), str) else "",
                "quant": info["quant"].strip() if isinstance(info.get("quant"), str) else "",
                "params": info["params"].strip() if isinstance(info.get("params"), str) else "",
                "notes": info["notes"].strip() if isinstance(info.get("notes"), str) else "",
                "tags": [t.strip() for t in tags_raw if isinstance(t, str) and t.strip()] if isinstance(tags_raw, list) else [],
            }
    return {"fleet": fleet, "models": models_out}


def redact_summary_tasks(summary: dict[str, Any], redact_tasks: Mapping[str, str]) -> None:
    """Rename matching task names and fixture_version slugs across summary rows."""
    fv_pattern = _redact_task_pattern(redact_tasks)
    if fv_pattern is None:
        return
    rows = [
        *summary.get("points", ()),
        *(task_row for group in summary.get("groups", ()) for task_row in group.get("tasks", ())),
    ]
    for row in rows:
        if not isinstance(row, dict):
            continue
        if (task := row.get("task")) in redact_tasks:
            row["task"] = redact_tasks[task]
        if isinstance(fv := row.get("fixture_version"), str):
            row["fixture_version"] = fv_pattern.sub(lambda m: redact_tasks[m.group(0)], fv)


_MIN_REDACTED_HOST_LEN = 3


def _sanitize_host_value(
    host: object,
    *,
    allowed_hosts: frozenset[str],
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
) -> str:
    if host is None:
        return ""
    if not isinstance(host, str):
        return "[redacted]"
    stripped = host.strip()
    if not stripped:
        return ""
    norm = stripped.lower()
    if norm == "unknown":
        return "unknown"
    clean = _sanitize_free_text(
        stripped,
        scrub_secrets=True,
        redact_pattern=redact_pattern,
        redact_tasks=redact_tasks,
    )
    ok = (
        norm in allowed_hosts
        and norm not in _SENSITIVE_KEYS
        and bool(_PUBLIC_FLEET_KEY_RE.match(stripped))
        and clean == stripped
    )
    return stripped if ok else "[redacted]"


def _collect_unapproved_hosts(
    summary: dict[str, Any],
    *,
    betterbench: list[dict[str, Any]] | None,
    kv_capacity: list[dict[str, Any]] | None,
    model_metadata: dict[str, Any] | None,
    allowed_hosts: frozenset[str],
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
) -> re.Pattern[str] | None:
    candidates: list[object] = [
        *(g.get("host") for g in summary.get("groups", ()) if isinstance(g, dict)),
        *(p.get("host") for p in summary.get("points", ()) if isinstance(p, dict)),
        *(
            t.get("host")
            for g in summary.get("groups", ())
            if isinstance(g, dict)
            for t in g.get("tasks", ())
            if isinstance(t, dict)
        ),
        *(b.get("host") for b in (betterbench or ()) if isinstance(b, dict)),
        *(k.get("host") for k in (kv_capacity or ()) if isinstance(k, dict)),
    ]
    if isinstance(model_metadata, dict) and isinstance(fleet := model_metadata.get("fleet"), dict):
        candidates.extend(fleet.keys())
    unapproved: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, str):
            continue
        stripped = raw.strip()
        if len(stripped) < _MIN_REDACTED_HOST_LEN or stripped.lower() in {"unknown", "unrecorded"}:
            continue
        sanitized = _sanitize_host_value(
            stripped,
            allowed_hosts=allowed_hosts,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
        )
        if sanitized == "[redacted]":
            unapproved.add(stripped)
    if not unapproved:
        return None
    ordered = sorted(unapproved, key=len, reverse=True)
    return re.compile("|".join(re.escape(h) for h in ordered), re.IGNORECASE)


def _sanitize_summary_row(
    row: dict[str, Any],
    *,
    clear_evidence: bool,
    allowed_hosts: frozenset[str],
    redact_pattern: re.Pattern[str] | None,
    redact_tasks: Mapping[str, str],
    extra_scrub_pattern: re.Pattern[str] | None,
) -> None:
    if clear_evidence:
        row["evidence"] = ""
    for key in _SENSITIVE_KEYS - ({"evidence"} if clear_evidence else set()):
        row.pop(key, None)
    if "host" in row:
        row["host"] = _sanitize_host_value(
            row.get("host"),
            allowed_hosts=allowed_hosts,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
        )
    for key, val in list(row.items()):
        if key in {"host", "evidence"} or not isinstance(val, str):
            continue
        row[key] = _sanitize_free_text(
            val,
            scrub_secrets=True,
            redact_pattern=redact_pattern,
            redact_tasks=redact_tasks,
            extra_scrub_pattern=extra_scrub_pattern,
        )


def sanitize_report_data(
    summary: dict[str, Any],
    *,
    betterbench: list[dict[str, Any]] | None = None,
    kv_capacity: list[dict[str, Any]] | None = None,
    model_metadata: dict[str, Any] | None = None,
    redact_tasks: Mapping[str, str] | None = None,
    public_fleet_hosts: frozenset[str] = _DEFAULT_PUBLIC_FLEET_HOSTS,
) -> None:
    """Strip filesystem evidence paths, secrets, and sensitive local endpoints in place."""
    rt = dict(redact_tasks or {})
    redact_pattern = _redact_task_pattern(rt)
    allowed_hosts = frozenset(h.strip().lower() for h in public_fleet_hosts if h.strip())
    unapproved_host_re = _collect_unapproved_hosts(
        summary,
        betterbench=betterbench,
        kv_capacity=kv_capacity,
        model_metadata=model_metadata,
        allowed_hosts=allowed_hosts,
        redact_pattern=redact_pattern,
        redact_tasks=rt,
    )
    for group in summary.get("groups", ()):
        if isinstance(group, dict):
            _sanitize_summary_row(
                group,
                clear_evidence=False,
                allowed_hosts=allowed_hosts,
                redact_pattern=redact_pattern,
                redact_tasks=rt,
                extra_scrub_pattern=unapproved_host_re,
            )
    summary_rows = [
        *summary.get("points", ()),
        *(task_row for group in summary.get("groups", ()) for task_row in group.get("tasks", ())),
    ]
    for row in summary_rows:
        if isinstance(row, dict):
            _sanitize_summary_row(
                row,
                clear_evidence=True,
                allowed_hosts=allowed_hosts,
                redact_pattern=redact_pattern,
                redact_tasks=rt,
                extra_scrub_pattern=unapproved_host_re,
            )
    for entry in (
        *(item for item in (betterbench or ()) if isinstance(item, dict)),
        *(item for item in (kv_capacity or ()) if isinstance(item, dict)),
    ):
        cleaned = _scrub_dict(
            entry,
            scrub_secrets=True,
            redact_pattern=redact_pattern,
            redact_tasks=rt,
            extra_scrub_pattern=unapproved_host_re,
        )
        entry.clear()
        entry.update(cleaned)
        if "host" in entry:
            entry["host"] = _sanitize_host_value(
                entry.get("host"),
                allowed_hosts=allowed_hosts,
                redact_pattern=redact_pattern,
                redact_tasks=rt,
            )
    if isinstance(model_metadata, dict):
        _sanitize_metadata_in_place(
            model_metadata,
            scrub_secrets=True,
            redact_pattern=redact_pattern,
            redact_tasks=rt,
            public_fleet_hosts=allowed_hosts,
            extra_scrub_pattern=unapproved_host_re,
        )


def _safe_json(data: object) -> str:
    return json.dumps(data, separators=(",", ":"), sort_keys=True, allow_nan=False).replace("</", "<\\/").replace("<!--", "\\u003c!--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


_SCATTER_HTML = """<!DOCTYPE html><html lang="en" data-theme="mocha"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>Model Reportcard</title><style>
:root,:root[data-theme="mocha"]{--bg:#1e1e2e;--mantle:#181825;--crust:#11111b;--surface0:#313244;--surface1:#45475a;--border:#45475a;--overlay:#6c7086;--text:#cdd6f4;--subtext:#a6adc8;--accent:#89b4fa;--accent2:#cba6f7;--green:#a6e3a1;--yellow:#f9e2af;--peach:#fab387;--red:#f38ba8;--teal:#94e2d5;--sky:#89dceb}
:root[data-theme="tokyonight"]{--bg:#1a1b26;--mantle:#16161e;--crust:#13141c;--surface0:#24283b;--surface1:#414868;--border:#414868;--overlay:#565f89;--text:#c0caf5;--subtext:#9aa5ce;--accent:#7aa2f7;--accent2:#bb9af7;--green:#9ece6a;--yellow:#e0af68;--peach:#ff9e64;--red:#f7768e;--teal:#73daca;--sky:#7dcfff}
*{box-sizing:border-box} body{font-family:ui-sans-serif,system-ui,-apple-system,sans-serif;margin:0;color:var(--text);background:var(--bg);line-height:1.45}
.wrap{max-width:1280px;margin:0 auto;padding:16px 20px 44px}
.topbar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;background:var(--mantle);border:1px solid var(--border);border-radius:10px;padding:10px 14px;margin-bottom:14px}
.brand{display:flex;align-items:baseline;gap:10px} .brand h1{margin:0;font-size:17px;letter-spacing:.01em;color:var(--text)} .brand span{font-size:12px;color:var(--subtext)}
.tabs{display:flex;flex-wrap:wrap;gap:6px} .tab{background:var(--surface0);color:var(--subtext);border:1px solid var(--border);border-radius:8px;padding:6px 12px;font-size:13px;font-weight:600;cursor:pointer;transition:background .15s,color .15s}
.tab:hover{color:var(--text);background:var(--surface1)} .tab.active{background:var(--accent);color:var(--crust);border-color:var(--accent)}
.top-right{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.btn{background:var(--surface0);color:var(--text);border:1px solid var(--border);border-radius:7px;padding:5px 10px;font-size:12px;font-weight:600;cursor:pointer} .btn:hover{background:var(--surface1)} .btn.active{border-color:var(--accent);color:var(--accent)}
select,input[type="number"],input[type="search"]{background:var(--surface0);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:4px 8px;font-size:12.5px}
input[type="number"]{width:84px;font-family:ui-monospace,monospace} input[type="search"]{min-width:240px}
label{font-size:12.5px;color:var(--subtext);display:inline-flex;align-items:center;gap:5px} input[type="checkbox"]{accent-color:var(--accent)}
.card{background:var(--mantle);border:1px solid var(--border);border-radius:10px;padding:14px 16px;margin-bottom:16px}
.card h2{margin:0 0 10px;font-size:15px;color:var(--text)} .card h3{margin:0 0 8px;font-size:13.5px;color:var(--accent)}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:8px 0 12px;font-size:12.5px}
.cost-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(165px,1fr));gap:8px 12px;margin-top:8px}
.cost-item{display:flex;flex-direction:column;gap:3px;background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:7px 9px}
.cost-item span{font-size:11px;color:var(--subtext)} .cost-item input{width:100%}
.cost-summary{margin-top:10px;padding:7px 10px;background:var(--bg);border:1px solid var(--border);border-radius:7px;font:12px ui-monospace,monospace;color:var(--teal);display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;align-items:center}
.panel{display:none} .panel.active{display:block}
.banner{padding:8px 12px;margin:8px 0;border:1px solid var(--yellow);background:var(--surface0);color:var(--yellow);border-radius:7px;display:none;font-size:12.5px}
svg{width:100%;max-width:1005px;height:auto;border:1px solid var(--border);border-radius:8px;background:var(--mantle);display:block}
.tip{position:fixed;pointer-events:none;background:var(--crust);color:var(--text);border:1px solid var(--border);padding:8px 10px;border-radius:6px;font:12px/1.45 ui-monospace,monospace;white-space:pre;display:none;z-index:20;box-shadow:0 8px 24px rgba(0,0,0,.45)}
.table-wrap{overflow-x:auto;margin-top:12px;border:1px solid var(--border);border-radius:8px}
table{border-collapse:collapse;width:100%;font:12px ui-monospace,monospace;background:var(--mantle)} th,td{border-bottom:1px solid var(--border);padding:6px 8px;text-align:left;white-space:nowrap} th{background:var(--surface0);color:var(--text);cursor:pointer;user-select:none;position:sticky;top:0} tr:hover td{background:var(--surface0)}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(195px,1fr));gap:12px;margin-bottom:16px}
.kpi{background:var(--mantle);border:1px solid var(--border);border-radius:10px;padding:12px 14px} .kpi .k-lbl{font-size:11.5px;color:var(--subtext);text-transform:uppercase;letter-spacing:.04em} .kpi .k-val{font-size:20px;font-weight:700;color:var(--text);margin:4px 0 2px} .kpi .k-sub{font-size:11.5px;color:var(--subtext)}
.meta-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:12px}
.meta-box{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:11px 13px;font-size:12.5px;color:var(--subtext)} .meta-box strong{color:var(--text)}
.pills{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.pill{background:var(--surface0);color:var(--subtext);border:1px solid var(--border);border-radius:999px;padding:3px 9px;font-size:11.5px;cursor:pointer} .pill:hover{color:var(--text)} .pill.active{background:var(--accent2);color:var(--crust);border-color:var(--accent2);font-weight:600}
.model-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(350px,1fr));gap:14px;margin-top:12px}
.mcard{background:var(--mantle);border:1px solid var(--border);border-radius:10px;padding:14px 15px;display:flex;flex-direction:column;gap:9px}
.mcard-hd{display:flex;justify-content:space-between;align-items:flex-start;gap:8px} .mcard-title{font-weight:700;font-size:14px;color:var(--text);display:flex;align-items:center;gap:7px;word-break:break-word}
.dot{width:10px;height:10px;border-radius:50%;flex:0 0 10px}
.badges{display:flex;flex-wrap:wrap;gap:5px} .badge{background:var(--surface0);color:var(--subtext);border:1px solid var(--border);border-radius:5px;padding:2px 6px;font:11px ui-monospace,monospace} .badge.ver{color:var(--sky)} .badge.shp{color:var(--peach)} .badge.pos{color:var(--green)} .badge.neg{color:var(--red)}
.bar-track{height:7px;background:var(--surface0);border-radius:999px;overflow:hidden} .bar-fill{height:100%;background:linear-gradient(90deg,var(--accent),var(--teal));border-radius:999px}
.kv-mini{display:grid;grid-template-columns:1fr 1fr;gap:5px 12px;font:11.5px ui-monospace,monospace;background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:8px 10px} .kv-mini div{display:flex;justify-content:space-between;gap:6px} .kv-mini span{color:var(--subtext)} .kv-mini b{color:var(--text)}
.mnotes{font-size:12px;color:var(--subtext)} section{margin-top:16px}
</style></head><body><div class="wrap">
<header class="topbar"><div class="brand"><h1>Model Reportcard</h1><span id="hdrSub"></span></div>
<nav class="tabs" role="tablist"><button class="tab" data-tab="about">About</button><button class="tab active" data-tab="suite">Test Suite</button><button class="tab" data-tab="betterbench">Better Bench</button><button class="tab" data-tab="models">About Models</button></nav>
<div class="top-right"><button id="costDrawerBtn" class="btn" type="button">Cost Facets \u25be</button><label>Theme <select id="themeSel"><option value="mocha" selected>Catppuccin Mocha</option><option value="tokyonight">Tokyo Night</option></select></label></div></header>
<div id="costPanel" class="card" style="display:none"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><h2 style="margin:0">Amortized Hardware &amp; Electricity Cost Facets</h2><button id="costReset" class="btn" type="button">Reset defaults</button></div>
<div class="cost-grid">
<div class="cost-item"><span>Base platform (€)</span><input id="costBase" type="number" min="0" step="50" value="1500"></div>
<div class="cost-item"><span>Radiance GPU unit (€)</span><input id="costGpu" type="number" min="0" step="50" value="1600"></div>
<div class="cost-item"><span>Electricity (€/kWh)</span><input id="costKwh" type="number" min="0" step="0.01" value="0.18"></div>
<div class="cost-item"><span>Amortization (years)</span><input id="costYears" type="number" min="0.25" step="0.5" value="3"></div>
<div class="cost-item"><span>Active utilization (%)</span><input id="costUtil" type="number" min="1" max="100" step="5" value="50"></div>
<div class="cost-item"><span>Strata CapEx (€)</span><input id="costStrata" type="number" min="0" step="50" value="0"></div>
<div class="cost-item"><span>Basalt CapEx (€)</span><input id="costBasalt" type="number" min="0" step="50" value="0"></div>
<div class="cost-item"><span>Platform overhead (W)</span><input id="costOverheadW" type="number" min="0" step="10" value="0"></div>
</div><div id="costSummary" class="cost-summary"></div></div>
<div id="tip" class="tip"></div>
<div id="tab-about" class="panel">
<div id="aboutKpis" class="kpi-grid"></div>
<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0">Amortization Rate &amp; Electricity Cost Curve</h2><div class="bar" style="margin:0"><label>Shape <select id="amortShape"><option value="tp4" selected>Radiance TP4 (4/4 GPUs)</option><option value="tp2">Radiance TP2 (2/4 GPUs)</option><option value="tp1">Radiance TP1 (1/4 GPU)</option></select></label><label>Metric <select id="amortMetric"><option value="total_hr" selected>Total Rate — €/active hr (HW + Elec)</option><option value="hw_hr">HW Amortization — €/active hr</option><option value="total_mo">Monthly Total — €/mo (HW + Elec)</option></select></label></div></div><div id="amortSub" style="font-size:12px;color:var(--subtext);margin:6px 0 8px"></div><svg id="amortChart" viewBox="0 0 960 400"></svg></div>
<div class="card"><h2>Amortized CapEx &amp; Hourly Hardware Rates</h2><div class="table-wrap"><table id="aboutRates"><thead><tr><th>Host / Shape</th><th>GPU Share</th><th>Allocated CapEx (€)</th><th>Monthly Amort (€/mo)</th><th>Hourly HW Rate (€/hr)</th><th>Active Hours</th></tr></thead><tbody id="aboutRatesBody"></tbody></table></div></div>
<div class="card"><h2>Ranked Model TCO Leaderboard (Live)</h2><div class="table-wrap"><table id="aboutTcoTbl"><thead><tr id="aboutTcoHead"></tr></thead><tbody id="aboutTcoBody"></tbody></table></div></div>
<div class="card"><h2>Fleet Hardware &amp; Methodology</h2><div id="aboutMeta" class="meta-grid"></div></div>
</div>
<div id="tab-suite" class="panel active"><div class="card"><h2>Interactive Score vs Cost / Speed / Capacity</h2><div class="bar">
<label>X Axis <select id="xAxis"><option value="x_seconds">Time (s)</option><option value="total_tokens">Total Tokens</option><option value="iteration">Iterations</option><option value="energy_wh">Energy (Wh)</option><option value="cost">Cost</option><option value="tco_total">Amortized Total Cost (HW + Elec €)</option><option value="elec_cost">Electricity Cost (€)</option><option value="tco_per_1m">Amortized Cost / 1M Tokens (€)</option><option value="bb_c1_tps">BetterBench c=1 (tok/s)</option><option value="bb_c8_tps">BetterBench c=8 agg (tok/s)</option><option value="bb_pp128k_tps">BetterBench 128k Prefill (tok/s)</option><option value="kv_sessions_at_ctx">Concurrent Sessions @ Target Ctx</option><option value="kv_max_tokens">Total KV Pool (tokens)</option></select></label>
<label>Target Ctx <select id="targetCtx"><option value="65536">64k</option><option value="131072">128k</option><option value="200000" selected>200k</option><option value="262144">256k</option><option value="524288">512k</option><option value="1048576">1M</option></select></label>
<label><input id="logX" type="checkbox" checked> Log X</label><label><input id="hideSmoke" type="checkbox"> Hide smoke tests</label><label><input id="showVerLinks" type="checkbox" checked> Show version arrows</label><label>Workflow <select id="fWf"><option value="">All</option><option value="engineering">Engineering</option><option value="pm">PM</option></select></label><label>Suite <select id="fSuite"><option value="">All</option></select></label><label>Host/Mode <select id="fHost"><option value="">All</option></select></label><label>Shape <select id="fShape"><option value="">All</option></select></label><label>Version <select id="fVer"><option value="">All</option></select></label>
<label>View <select id="fView"><option value="models" selected>Model overall</option><option value="groups">Group means</option><option value="final">Final per task</option><option value="all">All iterations + trajectories</option></select></label>
</div><div id="banner" class="banner"></div><svg id="plot" viewBox="0 0 1005 520"></svg><div class="table-wrap"><table id="tbl"><thead><tr id="thead"></tr></thead><tbody id="tbody"></tbody></table></div></div></div>
<div id="tab-betterbench" class="panel">
<div class="card"><div class="bar" style="margin:0"><label>Shape <select id="bbShape"><option value="">All</option></select></label><label>Version <select id="bbVer"><option value="">All</option></select></label><label>Target Ctx <select id="bbTargetCtx"><option value="65536">64k</option><option value="131072">128k</option><option value="200000" selected>200k</option><option value="262144">256k</option><option value="524288">512k</option><option value="1048576">1M</option></select></label></div></div>
<section id="bbSection" class="card" style="display:none;margin-top:0"><h2>BetterBench Capacity &amp; Scaling</h2><div class="bar"><label>Metric <select id="bbMode"><option value="conc_agg" selected>Concurrency — Aggregate tok/s (c=1..8)</option><option value="conc_per">Concurrency — Per-stream tok/s (c=1..8)</option><option value="conc_ttft">Concurrency — Median TTFT (ms)</option><option value="pref_tps">Prefill — Throughput tok/s (2k→128k)</option><option value="pref_ttft">Prefill — Median TTFT (ms)</option></select></label></div><svg id="bbChart" viewBox="0 0 960 440"></svg><div class="table-wrap"><table id="bbTable"><thead><tr id="bbThead"></tr></thead><tbody id="bbTbody"></tbody></table></div></section>
<section id="kvSection" class="card" style="display:none"><h2>Concurrency ↔ Context Capacity (KV Cache Pool)</h2><div class="bar"><span style="color:var(--subtext)">Hover or click any model in legend or table to spotlight</span></div><svg id="kvChart" viewBox="0 0 960 440"></svg><div class="table-wrap"><table id="kvTable"><thead><tr id="kvThead"></tr></thead><tbody id="kvTbody"></tbody></table></div></section>
<div id="bbEmpty" class="card" style="display:none;color:var(--subtext)">No BetterBench or KV capacity data was loaded into this report.</div>
</div>
<div id="tab-models" class="panel"><div class="card"><h2>About Models</h2><div class="bar"><input id="modelSearch" type="search" placeholder="Search models, families, tags, notes..."><div id="modelPills" class="pills"></div></div><div id="modelCards" class="model-grid"></div></div></div>
</div><script id="report-data" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.getElementById("report-data").textContent),$=id=>document.getElementById(id),svg=$("plot"),NS=svg.namespaceURI,tip=$("tip"),ban=$("banner");
const THEMES={mocha:{bg:"#1e1e2e",mantle:"#181825",crust:"#11111b",surface0:"#313244",surface1:"#45475a",border:"#45475a",overlay:"#6c7086",text:"#cdd6f4",subtext:"#a6adc8",accent:"#89b4fa",accent2:"#cba6f7",green:"#a6e3a1",yellow:"#f9e2af",peach:"#fab387",red:"#f38ba8",teal:"#94e2d5",sky:"#89dceb",pal:["#89b4fa","#f38ba8","#a6e3a1","#cba6f7","#fab387","#94e2d5","#f9e2af","#f5c2e7","#89dceb","#b4befe"]},tokyonight:{bg:"#1a1b26",mantle:"#16161e",crust:"#13141c",surface0:"#24283b",surface1:"#414868",border:"#414868",overlay:"#565f89",text:"#c0caf5",subtext:"#9aa5ce",accent:"#7aa2f7",accent2:"#bb9af7",green:"#9ece6a",yellow:"#e0af68",peach:"#ff9e64",red:"#f7768e",teal:"#73daca",sky:"#7dcfff",pal:["#7aa2f7","#f7768e","#9ece6a","#bb9af7","#ff9e64","#73daca","#e0af68","#7dcfff","#c0caf5","#2ac3de"]}};
const curTheme=()=>THEMES[document.documentElement.dataset.theme]||THEMES.mocha;
const el=(t,a,txt,s)=>{const n=s?document.createElementNS(NS,t):document.createElement(t);for(const[k,v]of Object.entries(a||{}))n.setAttribute(k,String(v));if(txt!=null)n.textContent=String(txt);return n;};
const fmt=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?(Number.isInteger(v)?String(v):v.toFixed(d)):"—",fmtCost=r=>r.cost==null?"—":`${fmt(r.cost,4)} ${r.cost_currency||""}`.trim(),hm=r=>`${r.host||"unrecorded"} / ${r.execution_mode||"unrecorded"}`;
const fmtTick=(v,xk,currs)=>{if(xk==="x_seconds")return v>=3600?`${(v/3600).toFixed(1)}h`:v>=60?`${Math.round(v/60)}m`:`${Math.round(v)}s`;if(xk==="total_tokens"||xk==="kv_max_tokens")return v>=1e6?`${(v/1e6).toFixed(1)}M`:v>=1e3?`${Math.round(v/1e3)}k`:String(Math.round(v));if(xk==="kv_sessions_at_ctx")return Math.abs(v-Math.round(v))<0.05?`${Math.round(v)} sess`:`${v.toFixed(1)} sess`;if(xk==="energy_wh")return v>=1000?`${(v/1000).toFixed(2)} kWh`:`${Math.round(v)} Wh`;if(xk==="tco_total"||xk==="elec_cost"||xk==="tco_per_1m")return`€${v>0&&v<0.01?v.toFixed(4):v.toFixed(2)}`;if(xk==="cost"){const sym=currs.length===1?(currs[0]==="USD"?"$":currs[0]==="EUR"?"€":`${currs[0]} `):"";return`${sym}${v>0&&v<0.01?v.toFixed(4):v.toFixed(2)}`;}if(xk==="iteration")return v.toFixed(1);if(xk==="bb_c1_tps"||xk==="bb_c8_tps"||xk==="bb_pp128k_tps")return v>=1e3?`${(v/1e3).toFixed(1)}k tok/s`:`${Math.round(v)} tok/s`;return fmt(v,v>=10?0:v>=1?2:4);};
const verNorm=v=>String(v||"").trim()||"unrecorded",verParts=v=>verNorm(v).replace(/^v/i,"").split(/[.-]/).map(t=>/^\\d+$/.test(t)?Number(t):t.toLowerCase()),verShort=v=>{const s=verNorm(v);return s==="unrecorded"?"unrec":(/^v/i.test(s)?s:`v${s}`);};
const cmpVer=(a,b)=>{const va=verNorm(a),vb=verNorm(b);if(va===vb)return 0;if(va==="unrecorded")return -1;if(vb==="unrecorded")return 1;const pa=verParts(va),pb=verParts(vb),n=Math.max(pa.length,pb.length);for(let i=0;i<n;i++){if(i>=pa.length)return -1;if(i>=pb.length)return 1;const x=pa[i],y=pb[i];if(x===y)continue;if(typeof x==="number"&&typeof y==="number")return x-y;return String(x).localeCompare(String(y));}return 0;};
const taskKey=(suite,task,mode)=>[suite||"",task||"",mode||""].join("\\0");
const computeSmokeKeys=pts=>{const m=new Map();pts.filter(p=>p.is_final&&p.valid!==false).forEach(p=>{const k=taskKey(p.suite,p.task,p.mode),e=m.get(k)||{models:new Set(),ok:true};e.models.add(String(p.model||"unknown"));if(p.pass!==true||p.y_score!==100)e.ok=false;m.set(k,e);});return new Set([...m.entries()].filter(([,e])=>e.models.size>=2&&e.ok).map(([k])=>k));};
const smokeKeys=computeSmokeKeys(D.points||[]),BB=D.betterbench||[],bbMapV=new Map(),bbMap=new Map(),bbAny=new Map();
const bbBetter=(cur,cand)=>!cur||(!String(cand.mode||"").toLowerCase().includes("simultaneous")&&String(cur.mode||"").toLowerCase().includes("simultaneous"));
BB.forEach(b=>{const m=String(b.model||"").toLowerCase(),h=String(b.host||"").toLowerCase(),v=verNorm(b.server_version).toLowerCase(),kv=`${m}\\0${h}\\0${v}`,k=`${m}\\0${h}`;if(bbBetter(bbMapV.get(kv),b))bbMapV.set(kv,b);if(bbBetter(bbMap.get(k),b))bbMap.set(k,b);if(bbBetter(bbAny.get(m),b))bbAny.set(m,b);});
const bbFor=r=>{const m=String(r.model||"").toLowerCase(),h=String(r.host||"").toLowerCase(),v=verNorm(r.server_version).toLowerCase();return bbMapV.get(`${m}\\0${h}\\0${v}`)||bbMap.get(`${m}\\0${h}`)||(h==="unrecorded"||!h?bbAny.get(m):null)||null;};
const withBB=r=>{const b=bbFor(r);return{...r,server_version:verNorm(r.server_version),bb_c1_tps:b?b.c1_tps:null,bb_c8_tps:b?b.c8_tps:null,bb_pp128k_tps:b?b.pp128k_tps:null};};
const CTX_LBL={32768:"32k",65536:"64k",131072:"128k",200000:"200k",262144:"256k",524288:"512k",1048576:"1M"},fmtTok=v=>v==null?"—":(v>=1e6?`${(v/1e6).toFixed(2)}M`:v>=1e3?`${Math.round(v/1e3)}k`:String(Math.round(v))),fmtCtx=v=>v==null?"—":(CTX_LBL[v]||fmtTok(v)),fmtEur=v=>typeof v==="number"&&Number.isFinite(v)?`€${v>0&&v<0.01?v.toFixed(4):v.toFixed(2)}`:"—",fmtDur=s=>typeof s==="number"&&Number.isFinite(s)?(s>=3600?`${(s/3600).toFixed(1)}h`:s>=60?`${(s/60).toFixed(1)}m`:`${Math.round(s)}s`):"—";
const KV=D.kv_capacity||[],kvMapV=new Map(),kvMap=new Map(),kvAny=new Map();
KV.forEach(k=>{const m=String(k.model||"").toLowerCase(),h=String(k.host||"").toLowerCase(),v=verNorm(k.server_version).toLowerCase(),kv=`${m}\\0${h}\\0${v}`,kh=`${m}\\0${h}`;if(!kvMapV.has(kv))kvMapV.set(kv,k);if(!kvMap.has(kh))kvMap.set(kh,k);if(!kvAny.has(m))kvAny.set(m,k);});
const kvFor=r=>{const m=String(r.model||"").toLowerCase(),h=String(r.host||"").toLowerCase(),v=verNorm(r.server_version).toLowerCase();return kvMapV.get(`${m}\\0${h}\\0${v}`)||kvMap.get(`${m}\\0${h}`)||(h==="unrecorded"||!h?kvAny.get(m):null)||null;};
const sessionsAtCtx=(kv,ctx)=>{if(!kv||!kv.kv_max_tokens||!kv.max_num_seqs||!ctx||ctx<=0)return null;if(kv.max_model_len&&ctx>kv.max_model_len)return 0;return Math.min(kv.max_num_seqs,Math.floor(kv.kv_max_tokens/ctx));};
const ctxAtFullC=kv=>{if(!kv||!kv.kv_max_tokens||!kv.max_num_seqs)return null;const per=Math.floor(kv.kv_max_tokens/kv.max_num_seqs);return kv.max_model_len?Math.min(kv.max_model_len,per):per;};
const withKV=(r,tCtx)=>{const k=kvFor(r),b=typeof bbFor==="function"?bbFor(r):null,sh=String((k&&k.shape)||(b&&b.shape)||r.shape||"").trim();return{...r,shape:sh,kv_max_tokens:k?k.kv_max_tokens:null,kv_sessions_at_ctx:k?sessionsAtCtx(k,tCtx):null,kv_max_seqs:k?k.max_num_seqs:null,kv_ctx_full_c:k?ctxAtFullC(k):null};};
const shapeOf=r=>{const k=kvFor(r),b=typeof bbFor==="function"?bbFor(r):null;return String((k&&k.shape)||(b&&b.shape)||r.shape||"").trim();};
const shapeGroup=s=>{const t=String(s||"").replace(/\\s*\\[[^\\]]*\\]\\s*$/,"").trim();return t||"unrecorded";};
const legendLabel=(m,sg,maxLen=36)=>{if(!sg||sg==="unrecorded")return m.slice(0,maxLen);const suf=` [${sg}]`,keep=Math.max(8,maxLen-suf.length);return(m.length>keep?m.slice(0,keep-1)+"\u2026":m)+suf;};
const COST_DEF={base:1500,gpu:1600,kwh:0.18,years:3,util:50,strata:0,basalt:0,overheadW:0};
const gpuShare=r=>{const h=String(r.host||"").toLowerCase();if(h!=="radiance")return 1;const sg=shapeGroup(r.shape||(typeof shapeOf==="function"?shapeOf(r):"")).toLowerCase();if(sg==="tp4")return 1;if(sg==="tp2")return 0.5;if(sg==="tp1")return 0.25;return 1;};
const computeTco=(row,cfg)=>{const c={...COST_DEF,...(cfg||{})},h=String(row.host||"").toLowerCase(),knownLocal=h==="radiance"||h==="strata"||h==="basalt",sh=gpuShare(row),capex=h==="radiance"?(c.base+4*c.gpu)*sh:h==="strata"?c.strata:h==="basalt"?c.basalt:0,activeHrs=Math.max(1,c.years*365.25*24*(c.util/100)),hwHourly=capex>0?capex/activeHrs:0,wallHrs=typeof row.x_seconds==="number"&&Number.isFinite(row.x_seconds)&&row.x_seconds>=0?row.x_seconds/3600:null,hwCost=wallHrs!=null&&knownLocal?(capex>0?hwHourly*wallHrs:0):null,elecWh=typeof row.energy_wh==="number"&&Number.isFinite(row.energy_wh)?row.energy_wh+c.overheadW*sh*(wallHrs||0):null,elecCost=elecWh!=null?(elecWh/1000)*c.kwh:(row.cost_currency==="EUR"&&typeof row.cost==="number"?row.cost:null),tcoTotal=hwCost!=null||elecCost!=null?(hwCost||0)+(elecCost||0):null,tcoPer1M=tcoTotal!=null&&typeof row.total_tokens==="number"&&row.total_tokens>0?tcoTotal/(row.total_tokens/1e6):null,monthlyCapex=capex/Math.max(1,c.years*12);return{gpu_share:sh,allocated_capex:capex,active_hours:activeHrs,hw_hourly:hwHourly,monthly_capex:monthlyCapex,elec_wh:elecWh,elec_cost:elecCost,hw_cost:hwCost,tco_total:tcoTotal,tco_per_1m:tcoPer1M};};
const AMORT_SHAPES={tp4:{label:"Radiance TP4",share:1,defW:420},tp2:{label:"Radiance TP2",share:0.5,defW:220},tp1:{label:"Radiance TP1",share:0.25,defW:120}},AMORT_YEARS=[1,2,3,4,5,7],AMORT_LOADS=[10,25,50,75,100];
const shapePowerWatts=(shapeKey,runs,cfg)=>{const meta=AMORT_SHAPES[shapeKey]||AMORT_SHAPES.tp4,c={...COST_DEF,...(cfg||{})},m=(runs||[]).filter(r=>String(r.host||"").toLowerCase()==="radiance"&&shapeGroup(r.shape).toLowerCase()===shapeKey&&typeof r.energy_wh==="number"&&r.energy_wh>0&&typeof r.x_seconds==="number"&&r.x_seconds>0),totWh=m.reduce((s,r)=>s+r.energy_wh,0),totH=m.reduce((s,r)=>s+r.x_seconds/3600,0),measActive=totH>0?totWh/totH:meta.defW,ov=c.overheadW*meta.share;return{activeW:measActive+ov,idleW:52*meta.share+ov,measured:totH>0,share:meta.share,label:meta.label};};
const amortPoint=(shapeKey,years,loadPct,cfg,activeW,idleW)=>{const meta=AMORT_SHAPES[shapeKey]||AMORT_SHAPES.tp4,c={...COST_DEF,...(cfg||{})},capex=(c.base+4*c.gpu)*meta.share,lf=Math.max(0.01,Math.min(1,loadPct/100)),yrs=Math.max(0.25,years),activeHrsYr=365.25*24*lf,hwHourly=capex/Math.max(1,yrs*activeHrsYr),hwMonthly=capex/Math.max(1,yrs*12),elecHourlyActive=(activeW/1000)*c.kwh,elecMonthly=(((activeW*lf+idleW*(1-lf))*730.5)/1000)*c.kwh,elecPerActiveHr=elecMonthly/Math.max(1,730.5*lf);return{capex,share:meta.share,years:yrs,loadPct,activeHrsYr,hwHourly,hwMonthly,elecHourlyActive,elecMonthly,elecPerActiveHr,totalHourly:hwHourly+elecPerActiveHr,totalMonthly:hwMonthly+elecMonthly};};
const META=D.model_metadata||{};
const readCostCfg=()=>{const num=(id,d)=>{const raw=$(id).value.trim();if(raw==="")return d;const v=Number(raw);return Number.isFinite(v)&&v>=0?v:d;};return{base:num("costBase",COST_DEF.base),gpu:num("costGpu",COST_DEF.gpu),kwh:num("costKwh",COST_DEF.kwh),years:Math.max(0.25,num("costYears",COST_DEF.years)),util:Math.max(1,Math.min(100,num("costUtil",COST_DEF.util))),strata:num("costStrata",COST_DEF.strata),basalt:num("costBasalt",COST_DEF.basalt),overheadW:num("costOverheadW",COST_DEF.overheadW)};};
const fillSel=(sel,vals)=>vals.forEach(v=>sel.appendChild(el("option",{value:v},v))),allRows=[...(D.points||[]),...(D.groups||[])],models=[...new Set(allRows.map(r=>String(r.model||"unknown")))].sort(),colOf=m=>{const p=curTheme().pal;return p[Math.max(0,models.indexOf(String(m)))%p.length];};
const suiteWfs=new Map();allRows.forEach(r=>{if(r.suite){const s=suiteWfs.get(r.suite)||new Set();if(r.workflow)s.add(r.workflow);suiteWfs.set(r.suite,s);}});const allSuites=[...suiteWfs.keys()].sort();
const syncSuites=()=>{const wf=$("fWf").value,sel=$("fSuite"),prev=sel.value,valid=allSuites.filter(s=>!wf||(suiteWfs.get(s)&&suiteWfs.get(s).has(wf)));sel.replaceChildren(el("option",{value:""},"All"),...valid.map(v=>el("option",{value:v},v)));sel.value=valid.includes(prev)?prev:"";};
syncSuites();fillSel($("fHost"),[...new Set(allRows.map(hm))].sort());
const allShapeMap=new Map(),allModelShapes=new Map();
allRows.forEach(r=>{const s=shapeOf(r),sg=shapeGroup(s);if(!allShapeMap.has(sg.toLowerCase()))allShapeMap.set(sg.toLowerCase(),sg);if(s){const m=String(r.model||"unknown"),ms=allModelShapes.get(m)||new Map();ms.set(sg.toLowerCase(),sg);allModelShapes.set(m,ms);}});
[...BB,...KV].forEach(r=>{const sg=shapeGroup(r.shape);if(!allShapeMap.has(sg.toLowerCase()))allShapeMap.set(sg.toLowerCase(),sg);});
const sortedShapes=[...allShapeMap.values()].sort((a,b)=>a==="unrecorded"?(b==="unrecorded"?0:1):b==="unrecorded"?-1:a.localeCompare(b,undefined,{numeric:true,sensitivity:"base"}));
const sortedVers=[...new Set([...allRows,...BB,...KV].map(r=>verNorm(r.server_version)))].sort((a,b)=>a==="unrecorded"?(b==="unrecorded"?0:1):b==="unrecorded"?-1:cmpVer(a,b));
fillSel($("fShape"),sortedShapes);fillSel($("bbShape"),sortedShapes);fillSel($("fVer"),sortedVers);fillSel($("bbVer"),sortedVers);
const COLS=[["model","Model",r=>r.model],["hm","Host/Mode",hm],["shape","Shape",r=>r.shape||null],["server_version","Version",r=>verNorm(r.server_version)],["workflow","Workflow",r=>r.workflow],["suite","Suite",r=>r.suite],["task","Task",r=>r.task],["y_score","Score",r=>r.y_score],["iteration","Iterations",r=>r.iteration],["turns","Turns",r=>r.turns],["x_seconds","Time (s)",r=>r.x_seconds],["total_tokens","Tokens",r=>r.total_tokens],["energy_wh","Energy (Wh)",r=>r.energy_wh],["elec_cost","Elec (€)",r=>r.elec_cost],["hw_cost","HW Amort (€)",r=>r.hw_cost],["tco_total","Total TCO (€)",r=>r.tco_total],["tco_per_1m","€/1M tok",r=>r.tco_per_1m],["outcome","Outcome",r=>r.outcome]];
let sortKey="y_score",sortAsc=false;COLS.forEach(([k,lbl])=>{const th=el("th",{},lbl);th.onclick=()=>{sortAsc=sortKey===k?!sortAsc:false;sortKey=k;draw();};$("thead").appendChild(th);});
const gRow=(g,hideSmoke)=>{const allTs=g.tasks||[],ts=hideSmoke?allTs.filter(t=>!smokeKeys.has(taskKey(g.suite,t.task,g.mode))):allTs;if(hideSmoke&&!ts.length)return null;const avg=k=>{const v=ts.map(t=>t[k]).filter(x=>typeof x==="number"&&Number.isFinite(x));return v.length?v.reduce((a,b)=>a+b,0)/v.length:null;},sv=verNorm(g.server_version);if(!hideSmoke)return withBB({model:g.model,mode:g.mode,suite:g.suite,workflow:g.workflow,host:g.host,execution_mode:g.execution_mode,server_version:sv,task:`${g.aggregate.valid_tasks}/${g.aggregate.planned_tasks} tasks`,y_score:g.flat_score,x_seconds:avg("delivery_time_s"),total_tokens:g.mean_tokens,iteration:g.mean_iterations,turns:avg("turns"),energy_wh:avg("energy_wh"),cost:g.cost_currency?avg("cost"):null,cost_currency:g.cost_currency,outcome:g.strict_pass_rate==null?"incomplete":`pass ${g.strict_pass_rate}%`,is_final:true,pass:g.strict_pass_rate===100,integrity_ok:true,valid:g.flat_score!=null});const validTs=ts.filter(t=>t.valid!==false),solved=validTs.filter(t=>t.pass_at_n===true).length,strict=validTs.length?Math.round(1000*solved/validTs.length)/10:null,score=validTs.length?avg("delivered_acceptance"):null,cCurrs=[...new Set(ts.map(t=>t.cost_currency).filter(Boolean))];return withBB({model:g.model,mode:g.mode,suite:g.suite,workflow:g.workflow,host:g.host,execution_mode:g.execution_mode,server_version:sv,task:`${validTs.length}/${ts.length} tasks`,y_score:score,x_seconds:avg("delivery_time_s"),total_tokens:avg("total_tokens"),iteration:avg("iterations"),turns:avg("turns"),energy_wh:avg("energy_wh"),cost:cCurrs.length===1?avg("cost"):null,cost_currency:cCurrs.length===1?cCurrs[0]:null,outcome:strict==null?"incomplete":`pass ${strict}%`,is_final:true,pass:strict===100,integrity_ok:true,valid:score!=null});};
const intelScore=p=>p.pass?Number(p.y_score):(p.outcome==="non_convergence"?Math.min(Number(p.y_score||0),50):Number(p.y_score||0));
const mRows=fp=>{const grp=new Map();fp.forEach(p=>{const k=[p.model,p.host||"unrecorded",p.execution_mode||"unrecorded",verNorm(p.server_version),p.run_id||"unrecorded",p.workflow||""].join("\\0");(grp.get(k)||grp.set(k,[]).get(k)).push(p);});return[...grp.values()].map(arr=>{const n=arr.length,f=arr[0],num=k=>arr.map(p=>p[k]).filter(v=>typeof v==="number"&&Number.isFinite(v)),sum=k=>{const v=num(k);return v.length?v.reduce((a,b)=>a+b,0):null;},avg=k=>{const v=num(k);return v.length?v.reduce((a,b)=>a+b,0)/v.length:null;},solved=arr.filter(p=>p.pass===true).length,meanIntel=arr.reduce((a,p)=>a+intelScore(p),0)/n,suites=[...new Set(arr.map(p=>p.suite).filter(Boolean))].sort(),cVals=num("cost"),cCurrs=[...new Set(arr.map(p=>p.cost_currency).filter(Boolean))],costOk=cVals.length>0&&cCurrs.length<=1;return withBB({model:f.model,mode:"overall",suite:suites.length===1?suites[0]:suites.length?`${suites.length} suites`:"—",workflow:f.workflow,host:f.host,execution_mode:f.execution_mode,server_version:verNorm(f.server_version),run_id:f.run_id,task:`${solved}/${n} solved`,y_score:meanIntel,x_seconds:sum("x_seconds"),total_tokens:sum("total_tokens"),iteration:avg("iteration"),turns:sum("turns"),energy_wh:sum("energy_wh"),cost:costOk?cVals.reduce((a,b)=>a+b,0):null,cost_currency:costOk&&cCurrs.length===1?cCurrs[0]:null,outcome:`strict ${solved}/${n}`,is_final:true,pass:solved===n,integrity_ok:arr.every(p=>p.integrity_ok!==false),valid:true});});};
const placeTip=e=>{const w=tip.offsetWidth||0,h=tip.offsetHeight||0,x=Math.max(8,Math.min(e.clientX+12,window.innerWidth-w-8)),y=e.clientY+12+h>window.innerHeight-8?Math.max(8,e.clientY-h-12):Math.max(8,Math.min(e.clientY+12,window.innerHeight-h-8));tip.style.left=x+"px";tip.style.top=y+"px";};
const bindTip=(node,info)=>{node.onmouseenter=e=>{tip.textContent=info;tip.style.display="block";placeTip(e);};node.onmousemove=placeTip;node.onmouseleave=()=>{tip.style.display="none";};};
const buildRunRollups=(cfg,tCtx)=>{const byRun=new Map();(D.points||[]).filter(p=>p.is_final&&p.valid!==false).forEach(p=>{const k=[p.model,p.host||"unrecorded",p.execution_mode||"unrecorded",verNorm(p.server_version),p.run_id||"unrecorded"].join("\\0");(byRun.get(k)||byRun.set(k,[]).get(k)).push(p);});return[...byRun.values()].map(arr=>{const f=arr[0],eng=arr.filter(p=>p.workflow!=="pm"),pm=arr.filter(p=>p.workflow==="pm"),agg=a=>{const n=a.length,sol=a.filter(p=>p.pass===true).length,sc=n?a.reduce((s,p)=>s+intelScore(p),0)/n:null;return{n,sol,sc};},num=k=>arr.map(p=>p[k]).filter(v=>typeof v==="number"&&Number.isFinite(v)),sum=k=>{const v=num(k);return v.length?v.reduce((a,b)=>a+b,0):null;},base=withKV(withBB({model:f.model,host:f.host||"unrecorded",execution_mode:f.execution_mode||"unrecorded",run_id:f.run_id||"unrecorded",server_version:verNorm(f.server_version),x_seconds:sum("x_seconds"),total_tokens:sum("total_tokens"),energy_wh:sum("energy_wh"),cost:sum("cost"),cost_currency:arr.find(p=>p.cost_currency)?.cost_currency||null}),tCtx),tco=computeTco(base,cfg);return{...base,...tco,all:agg(arr),eng:agg(eng),pm:agg(pm),y_score:agg(arr).sc,kv:kvFor(base),bb:bbFor(base)};});};
function renderCostSummary(){
  const c=readCostCfg(),tp4=computeTco({host:"radiance",shape:"tp4"},c),tp2=computeTco({host:"radiance",shape:"tp2"},c),hDay=(24*c.util/100).toFixed(1);
  $("costSummary").replaceChildren(el("span",{},`Radiance TP4: €${Math.round(tp4.allocated_capex)} (€${tp4.monthly_capex.toFixed(0)}/mo, €${tp4.hw_hourly.toFixed(2)}/hr) | TP2: €${Math.round(tp2.allocated_capex)} (€${tp2.hw_hourly.toFixed(2)}/hr)`),el("span",{},`${c.util}% util = ${hDay} h/day (${Math.round(tp4.active_hours).toLocaleString()} active hrs) | €${c.kwh.toFixed(2)}/kWh`));
}
function draw(){
  const TH=curTheme(),cfg=readCostCfg(),xk=$("xAxis").value,tCtx=Number($("targetCtx").value)||200000,tCtxLbl=fmtCtx(tCtx),logX=$("logX").checked,hideSmoke=$("hideSmoke").checked,showVerLinks=$("showVerLinks").checked,wf=$("fWf").value,su=$("fSuite").value,ho=$("fHost").value,sh=$("fShape").value,ver=$("fVer").value,vw=$("fView").value,isAgg=vw==="models"||vw==="groups";
  const flt=r=>(!wf||r.workflow===wf)&&(!su||r.suite===su)&&(!ho||hm(r)===ho)&&(!sh||shapeGroup(shapeOf(r)).toLowerCase()===sh.toLowerCase())&&(!ver||verNorm(r.server_version)===ver),keepPt=p=>!hideSmoke||!smokeKeys.has(taskKey(p.suite,p.task,p.mode));
  const baseRows=vw==="models"?mRows((D.points||[]).filter(p=>p.is_final&&p.valid!==false&&keepPt(p)&&flt(p))):(vw==="groups"?(D.groups||[]).map(g=>gRow(g,hideSmoke)).filter(Boolean):(D.points||[]).filter(p=>(vw==="all"||p.is_final)&&keepPt(p)).map(withBB)).filter(flt);
  const rows=baseRows.map(r=>{const k=withKV(r,tCtx);return{...k,...computeTco(k,cfg)};});
  const pts=rows.filter(r=>r.valid!==false&&typeof r.y_score==="number"&&typeof r[xk]==="number"),currs=[...new Set(pts.map(r=>r.cost_currency).filter(Boolean))];
  const xLabels={x_seconds:vw==="models"?"Total Time (s)":"Time (s)",total_tokens:"Total Tokens",iteration:isAgg?"Mean Iterations":"Iterations",energy_wh:"Energy (Wh)",cost:currs.length===1?`Cost (${currs[0]})`:currs.length>1?"Cost (mixed)":"Cost",tco_total:"Amortized Total Cost (HW + Elec €)",elec_cost:"Electricity Cost (€)",tco_per_1m:"Amortized Cost / 1M Tokens (€)",bb_c1_tps:"BetterBench c=1 (tok/s)",bb_c8_tps:"BetterBench c=8 agg (tok/s)",bb_pp128k_tps:"BetterBench 128k Prefill (tok/s)",kv_sessions_at_ctx:`Concurrent Sessions @ ${tCtxLbl}`,kv_max_tokens:"Total KV Pool (tokens)"};
  ban.style.display=!pts.length||(xk==="cost"&&currs.length>1)?"block":"none";
  if(!pts.length)ban.textContent=`No data available for ${xLabels[xk]} under current filters.`;else if(xk==="cost"&&currs.length>1)ban.textContent=`Mixed currencies (${currs.join(", ")}) shown; compare within one currency.`;
  svg.replaceChildren();
  const defs=el("defs",{},null,1),mrk=el("marker",{id:"vArrow",viewBox:"0 0 10 10",refX:8,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"},null,1);mrk.appendChild(el("path",{d:"M 0 1 L 10 5 L 0 9 z",fill:TH.subtext},null,1));defs.appendChild(mrk);svg.appendChild(defs);
  const W=1005,L=68,R=285,T=30,B=58,H=Math.max(520,T+100+models.length*20),pw=W-L-R,ph=H-T-B,xs=pts.map(r=>Math.max(0,r[xk])),rawMax=Math.max(0,...xs),maxX=rawMax>0?rawMax:1,minX=xs.length?Math.min(...xs):0;
  svg.setAttribute("viewBox",`0 0 ${W} ${H}`);
  const pos=xs.filter(v=>v>0),minPos=pos.length?Math.min(...pos):1e-3,maxPos=pos.length?Math.max(...pos):1,lMin=Math.log10(Math.max(minPos,1e-3)),lMax=Math.log10(Math.max(maxPos,1e-3)),lPad=(lMax-lMin)*0.08||0.35,loL=lMin-lPad,hiL=lMax+lPad;
  const pad=(maxX-minX)*0.08||maxX*0.1||1,lo=minX>0&&(maxX-minX)/maxX<0.85?Math.max(0,minX-pad):0,hi=rawMax>0?maxX+pad:1;
  const sx=v=>{const t=logX?(Math.log10(Math.max(v,1e-3))-loL)/((hiL-loL)||1):(Math.max(0,v)-lo)/((hi-lo)||1);return L+pw*Math.max(0,Math.min(1,t));},sy=y=>T+ph*(1-Math.max(0,Math.min(100,y))/100);
  for(let s=0;s<=100;s+=20){const y=sy(s);svg.appendChild(el("line",{x1:L,y1:y,x2:L+pw,y2:y,stroke:TH.surface0},null,1));svg.appendChild(el("text",{x:L-8,y:y+4,"text-anchor":"end","font-size":11,fill:TH.subtext},s,1));}
  for(let i=0;i<=5;i++){const f=i/5,xv=logX?Math.pow(10,loL+(hiL-loL)*f):lo+(hi-lo)*f,x=L+pw*f;svg.appendChild(el("line",{x1:x,y1:T,x2:x,y2:T+ph,stroke:TH.surface0,"stroke-opacity":0.65},null,1));svg.appendChild(el("text",{x,y:T+ph+18,"text-anchor":"middle","font-size":11,fill:TH.subtext},fmtTick(xv,xk,currs),1));}
  svg.appendChild(el("line",{x1:L,y1:T+ph,x2:L+pw,y2:T+ph,stroke:TH.overlay},null,1));svg.appendChild(el("line",{x1:L,y1:T,x2:L,y2:T+ph,stroke:TH.overlay},null,1));svg.appendChild(el("text",{x:L+pw/2,y:H-14,"text-anchor":"middle","font-size":12,fill:TH.text},xLabels[xk]+(logX?" (log10)":""),1));svg.appendChild(el("text",{x:18,y:T+ph/2,"text-anchor":"middle",transform:`rotate(-90 18 ${T+ph/2})`,"font-size":12,fill:TH.text},"Score (0-100)",1));
  if(vw==="all"){const tr=new Map();pts.forEach(p=>{const k=[p.model,p.mode,p.suite,p.host,p.execution_mode,verNorm(p.server_version),p.run_id,p.fixture_version,p.prompt_sha256,p.task].join("\\0");(tr.get(k)||tr.set(k,[]).get(k)).push(p);});tr.forEach(a=>{if(a.length<2)return;a.sort((x,y)=>(x.iteration||0)-(y.iteration||0));svg.appendChild(el("polyline",{points:a.map(p=>`${sx(p[xk]).toFixed(1)},${sy(p.y_score).toFixed(1)}`).join(" "),fill:"none",stroke:colOf(a[0].model),"stroke-opacity":0.45,"stroke-width":1.5},null,1));});}
  const olderSet=new Set(),deltaMap=new Map(),verLabels=[];let hasVerLinks=false;
  if(isAgg&&showVerLinks){const vg=new Map();pts.forEach(r=>{const k=(vw==="models"?[r.model,r.host||"unrecorded",r.workflow||""]:[r.model,r.host||"unrecorded",r.suite||"",r.mode||"",r.workflow||""]).join("\\0");(vg.get(k)||vg.set(k,[]).get(k)).push(r);});vg.forEach(arr=>{if(new Set(arr.map(r=>verNorm(r.server_version))).size<2)return;hasVerLinks=true;arr.sort((a,b)=>cmpVer(a.server_version,b.server_version));const maxV=verNorm(arr[arr.length-1].server_version);arr.forEach(r=>{if(verNorm(r.server_version)!==maxV)olderSet.add(r);verLabels.push(r);});for(let i=1;i<arr.length;i++){const prev=arr[i-1],cur=arr[i];if(verNorm(prev.server_version)===verNorm(cur.server_version))continue;const x1=sx(prev[xk]),y1=sy(prev.y_score),x2=sx(cur[xk]),y2=sy(cur.y_score),dx=x2-x1,dy=y2-y1,dist=Math.hypot(dx,dy);if(dist>10){const ux=dx/dist,uy=dy/dist;svg.appendChild(el("line",{x1:(x1+ux*6).toFixed(1),y1:(y1+uy*6).toFixed(1),x2:(x2-ux*8).toFixed(1),y2:(y2-uy*8).toFixed(1),stroke:colOf(cur.model),"stroke-width":1.6,"stroke-dasharray":"4,3","stroke-opacity":0.85,"marker-end":"url(#vArrow)"},null,1));}const ds=cur.y_score-prev.y_score,dsTxt=`${ds>=0?"+":""}${fmt(ds,2)}`,dxPct=prev[xk]>0?((cur[xk]-prev[xk])/prev[xk])*100:null,dxTxt=dxPct==null?"—":`${dxPct>=0?"+":""}${dxPct.toFixed(1)}%`;deltaMap.set(cur,`\\nΔ vs ${verNorm(prev.server_version)}: score ${dsTxt}, x ${dxTxt}`);}});}
  const posMap=new Map(),ptBuckets=new Map();
  pts.forEach(r=>{const px=sx(r[xk]),py=sy(r.y_score),bk=`${Math.round(px/5)}\\0${Math.round(py/5)}`;posMap.set(r,{px,py,bucket:null});(ptBuckets.get(bk)||ptBuckets.set(bk,[]).get(bk)).push(r);});
  ptBuckets.forEach(arr=>{const m=arr.length;if(m<=1)return;arr.forEach((r,idx)=>{const p=posMap.get(r),dx=(idx-(m-1)/2)*Math.min(9,36/m);p.px=Math.max(L+2,Math.min(L+pw-2,p.px+dx));p.bucket=arr;});});
  pts.forEach(r=>{const c=colOf(r.model),pos=posMap.get(r),px=pos.px,py=pos.py,bArr=pos.bucket,op=olderSet.has(r)?0.6:1,fill=isAgg?c:(r.is_final&&r.pass?c:TH.mantle),stroke=isAgg?c:(r.integrity_ok===false?TH.red:c),mk=r.workflow==="pm"?el("rect",{x:(px-5).toFixed(1),y:(py-5).toFixed(1),width:10,height:10,fill,stroke,"stroke-width":2,"fill-opacity":op,"stroke-opacity":op},null,1):el("circle",{cx:px.toFixed(1),cy:py.toFixed(1),r:5.5,fill,stroke,"stroke-width":2,"fill-opacity":op,"stroke-opacity":op},null,1),bbLine=r.bb_c1_tps!=null||r.bb_c8_tps!=null||r.bb_pp128k_tps!=null?`\\nbb: c1=${fmt(r.bb_c1_tps,1)} | c8=${fmt(r.bb_c8_tps,1)} | pp128k=${fmt(r.bb_pp128k_tps,0)} tok/s`:"",kvLine=r.kv_max_tokens!=null?`\\nkv: ${fmtTok(r.kv_max_tokens)} pool | ${r.kv_sessions_at_ctx==null?"—":`${r.kv_sessions_at_ctx}\u00d7${tCtxLbl}`} | ${fmtTok(r.kv_ctx_full_c)}@c${r.kv_max_seqs}`:"",tcoLine=r.tco_total!=null||r.elec_cost!=null?`\\nelec: ${fmtEur(r.elec_cost)} | hw: ${fmtEur(r.hw_cost)} | total TCO: ${fmtEur(r.tco_total)} (${fmtEur(r.tco_per_1m)}/1M tok)`:"",ovLine=bArr&&bArr.length>1?`\\nOverlapping (${bArr.length}):\\n`+bArr.map(o=>{const osg=o.shape?`, ${shapeGroup(o.shape)}`:"";return`  \u2022 ${o.model} (${verNorm(o.server_version)}${osg}, score ${fmt(o.y_score)}, x=${fmtTick(o[xk],xk,currs)})`;}).join("\\n"):"",info=`model: ${r.model}\\nhost/mode: ${hm(r)} | shape: ${r.shape||"—"}\\nversion: ${verNorm(r.server_version)}\\nsuite: ${r.suite} (${r.workflow})\\ntask: ${r.task}\\nscore: ${fmt(r.y_score)} | iter: ${fmt(r.iteration)} | turns: ${fmt(r.turns,1)}\\ntime: ${fmt(r.x_seconds)}s | tokens: ${fmt(r.total_tokens,0)}\\nenergy: ${fmt(r.energy_wh)} Wh | cost: ${fmtCost(r)}${tcoLine}${bbLine}${kvLine}\\noutcome: ${r.outcome||"—"} | pass: ${r.pass?"true":"false"}${deltaMap.get(r)||""}${ovLine}`;bindTip(mk,info);svg.appendChild(mk);});
  verLabels.forEach(r=>{const pos=posMap.get(r),px=pos?pos.px:sx(r[xk]),py=pos?pos.py:sy(r.y_score);svg.appendChild(el("text",{x:(px+8).toFixed(1),y:(py-6).toFixed(1),"font-size":10,"font-family":"ui-monospace,monospace",fill:colOf(r.model),"fill-opacity":olderSet.has(r)?0.7:1},verShort(r.server_version),1));});
  const rowModelShapes=new Map();rows.forEach(r=>{if(!r.shape)return;const m=String(r.model||"unknown"),ms=rowModelShapes.get(m)||new Map(),sg=shapeGroup(r.shape);ms.set(sg.toLowerCase(),sg);rowModelShapes.set(m,ms);});
  const lx=L+pw+16;svg.appendChild(el("text",{x:lx,y:T+8,"font-size":12,"font-weight":"bold",fill:TH.text},"Model",1));models.forEach((m,i)=>{const ly=T+26+i*20,ms=rowModelShapes.get(m)||allModelShapes.get(m),sg=ms&&ms.size===1?[...ms.values()][0]:null;svg.appendChild(el("circle",{cx:lx+6,cy:ly,r:5,fill:colOf(m)},null,1));svg.appendChild(el("text",{x:lx+16,y:ly+4,"font-size":11,fill:TH.text},legendLabel(m,sg),1));});
  let lyBase=T+38+models.length*20;svg.appendChild(el("text",{x:lx,y:lyBase,"font-size":11,fill:TH.subtext},"Shape: ● Engineering   ■ PM",1));lyBase+=16;
  if(hasVerLinks){svg.appendChild(el("text",{x:lx,y:lyBase,"font-size":11,fill:TH.subtext},"Arrow: older → newer version",1));lyBase+=16;}
  if(!isAgg){svg.appendChild(el("text",{x:lx,y:lyBase,"font-size":11,fill:TH.subtext},"Fill: Solid = pass  ○ = fail",1));svg.appendChild(el("text",{x:lx,y:lyBase+16,"font-size":11,fill:TH.red},"Outline: Red = integrity",1));}
  const col=COLS.find(c=>c[0]===sortKey)||COLS.find(c=>c[0]==="y_score"),sorted=[...rows].sort((a,b)=>{const va=col[2](a),vb=col[2](b);if(va==null&&vb==null)return 0;if(va==null)return 1;if(vb==null)return -1;return(typeof va==="number"&&typeof vb==="number"?va-vb:String(va).localeCompare(String(vb)))*(sortAsc?1:-1);});
  $("tbody").replaceChildren(...sorted.map(r=>{const tr=el("tr");[r.model,hm(r),r.shape||"—",verNorm(r.server_version),r.workflow,r.suite,r.task,fmt(r.y_score),fmt(r.iteration),fmt(r.turns,1),fmt(r.x_seconds),fmt(r.total_tokens,0),fmt(r.energy_wh),fmtEur(r.elec_cost),fmtEur(r.hw_cost),fmtEur(r.tco_total),fmtEur(r.tco_per_1m),r.outcome||"—"].forEach(v=>tr.appendChild(el("td",{},v)));return tr;}));
}
const bbOnlyModels=[...new Set(BB.map(b=>String(b.model||b.label)).filter(m=>!models.includes(m)))].sort();
const bbCol=b=>{const p=curTheme().pal,m=String(b.model||b.label),idx=models.indexOf(m);return idx>=0?p[idx%p.length]:p[(models.length+Math.max(0,bbOnlyModels.indexOf(m)))%p.length];};
const bbHostShape=b=>[b.host||"unknown",b.shape||b.mode||""].filter(Boolean).join(" / ");
const BB_DASH=["","6,3","2,2","8,3,2,3"];
const BB_COLS=[["label","Label / Model",b=>b.label||b.model],["hs","Host / Shape",bbHostShape],["server_version","Version",b=>verNorm(b.server_version)],["c1_tps","c=1",b=>b.c1_tps],["c2_tps","c=2",b=>b.c2_tps],["c4_tps","c=4",b=>b.c4_tps],["c8_tps","c=8 agg",b=>b.c8_tps],["c8_ttft_ms","c=8 TTFT",b=>b.c8_ttft_ms],["pp32k_tps","32k PP",b=>b.pp32k_tps],["pp128k_tps","128k PP",b=>b.pp128k_tps]];
let bbSortKey="c8_tps",bbSortAsc=false;
if(BB.length){$("bbSection").style.display="block";BB_COLS.forEach(([k,lbl])=>{const th=el("th",{},lbl);th.onclick=()=>{bbSortAsc=bbSortKey===k?!bbSortAsc:false;bbSortKey=k;drawBB();};$("bbThead").appendChild(th);});}
function drawBB(){
  if(!BB.length)return;
  const TH=curTheme(),mode=$("bbMode").value,sh=$("fShape").value,ver=$("fVer").value,bsvg=$("bbChart"),isPref=mode.startsWith("pref_"),isTtft=mode.endsWith("_ttft");
  const bbList=BB.filter(b=>(!ver||verNorm(b.server_version)===ver)&&(!sh||shapeGroup(b.shape).toLowerCase()===sh.toLowerCase()));
  const versByModel=new Map();bbList.forEach(b=>{const m=String(b.model||b.label),s=versByModel.get(m)||new Set();s.add(verNorm(b.server_version));versByModel.set(m,s);});
  const sortedVersByModel=new Map([...versByModel.entries()].map(([m,s])=>[m,[...s].sort(cmpVer)]));
  const bbDash=b=>{if(String(b.mode||"").toLowerCase().includes("simultaneous"))return"5,3";const vs=sortedVersByModel.get(String(b.model||b.label))||[];const idx=vs.indexOf(verNorm(b.server_version));return vs.length>1?BB_DASH[Math.max(0,idx)%BB_DASH.length]:"";};
  const bbLbl=b=>{const base=String(b.label||b.model),vs=sortedVersByModel.get(String(b.model||b.label))||[],v=verNorm(b.server_version);return vs.length>1&&v!=="unrecorded"&&!base.includes(v)?`${base} [${verShort(v)}]`:base;};
  const series=bbList.map(b=>{const pts=(isPref?(b.prefill||[]).map(p=>({x:p.depth,y:isTtft?p.ttft_p50_ms:p.pp_p50_tps,ttft:p.ttft_p50_ms,tps:p.pp_p50_tps,extra:`depth=${p.depth}`})):(b.concurrency||[]).map(c=>({x:c.level,y:mode==="conc_agg"?c.aggregate_tps:mode==="conc_per"?c.per_stream_tps:c.ttft_p50_ms,ttft:c.ttft_p50_ms,tps:c.aggregate_tps,extra:`c=${c.level} (${c.ok}/${c.requests} ok)`}))).filter(p=>typeof p.x==="number"&&typeof p.y==="number"&&Number.isFinite(p.y));return{b,pts};});
  const xs=[...new Set(series.flatMap(s=>s.pts.map(p=>p.x)))].sort((a,b)=>a-b);
  const ys=series.flatMap(s=>s.pts.map(p=>p.y)),maxY=Math.max(1,...ys)*1.1;
  bsvg.replaceChildren();
  const W=960,L=72,R=260,T=26,B=54,H=Math.max(440,T+B+bbList.length*19+24),pw=W-L-R,ph=H-T-B;
  bsvg.setAttribute("viewBox",`0 0 ${W} ${H}`);
  const bx=x=>{const idx=xs.indexOf(x);return xs.length<=1?L+pw/2:L+pw*(idx/(xs.length-1));},by=y=>T+ph*(1-Math.max(0,y)/(maxY||1));
  const fmtY=v=>isTtft?(v>=1000?`${(v/1000).toFixed(1)}s`:`${Math.round(v)}ms`):(v>=1e3?`${(v/1e3).toFixed(1)}k`:String(Math.round(v)));
  for(let i=0;i<=5;i++){const v=maxY*(i/5),y=by(v);bsvg.appendChild(el("line",{x1:L,y1:y,x2:L+pw,y2:y,stroke:TH.surface0},null,1));bsvg.appendChild(el("text",{x:L-8,y:y+4,"text-anchor":"end","font-size":11,fill:TH.subtext},fmtY(v),1));}
  xs.forEach(x=>{const px=bx(x),lbl=isPref?(x>=1000?`${Math.round(x/1000)}k`:String(x)):`c=${x}`;bsvg.appendChild(el("line",{x1:px,y1:T,x2:px,y2:T+ph,stroke:TH.surface0,"stroke-opacity":0.65},null,1));bsvg.appendChild(el("text",{x:px,y:T+ph+18,"text-anchor":"middle","font-size":11,fill:TH.subtext},lbl,1));});
  bsvg.appendChild(el("line",{x1:L,y1:T+ph,x2:L+pw,y2:T+ph,stroke:TH.overlay},null,1));bsvg.appendChild(el("line",{x1:L,y1:T,x2:L,y2:T+ph,stroke:TH.overlay},null,1));
  bsvg.appendChild(el("text",{x:L+pw/2,y:H-12,"text-anchor":"middle","font-size":12,fill:TH.text},isPref?"Prompt Depth (tokens)":"Concurrency Level",1));
  bsvg.appendChild(el("text",{x:18,y:T+ph/2,"text-anchor":"middle",transform:`rotate(-90 18 ${T+ph/2})`,"font-size":12,fill:TH.text},isTtft?"Median TTFT (ms)":"Throughput (tok/s)",1));
  series.forEach(({b,pts})=>{const c=bbCol(b),dash=bbDash(b);if(pts.length>1){const pl=el("polyline",{points:pts.map(p=>`${bx(p.x).toFixed(1)},${by(p.y).toFixed(1)}`).join(" "),fill:"none",stroke:c,"stroke-width":2},null,1);if(dash)pl.setAttribute("stroke-dasharray",dash);bsvg.appendChild(pl);}pts.forEach(p=>{const ci=el("circle",{cx:bx(p.x).toFixed(1),cy:by(p.y).toFixed(1),r:4.5,fill:c,stroke:TH.mantle,"stroke-width":1.5},null,1),valTxt=isTtft?`${fmt(p.y,1)} ms`:`${fmt(p.y,1)} tok/s`,info=`label: ${b.label}\\nmodel: ${b.model}\\nhost/shape: ${bbHostShape(b)}${b.mode?` (${b.mode})`:""}\\nversion: ${verNorm(b.server_version)}\\n${p.extra}\\nvalue: ${valTxt}\\nTTFT p50: ${fmt(p.ttft,1)} ms`;bindTip(ci,info);bsvg.appendChild(ci);});});
  const lx=L+pw+16;bsvg.appendChild(el("text",{x:lx,y:T+8,"font-size":12,"font-weight":"bold",fill:TH.text},"Sweep",1));
  bbList.forEach((b,i)=>{const ly=T+26+i*19,c=bbCol(b),dash=bbDash(b),ln=el("line",{x1:lx,y1:ly,x2:lx+14,y2:ly,stroke:c,"stroke-width":2.5},null,1);if(dash)ln.setAttribute("stroke-dasharray",dash);bsvg.appendChild(ln);bsvg.appendChild(el("text",{x:lx+20,y:ly+4,"font-size":11,fill:TH.text},bbLbl(b).slice(0,32),1));});
  const col=BB_COLS.find(c=>c[0]===bbSortKey)||BB_COLS[6],sorted=[...bbList].sort((a,b)=>{const va=col[2](a),vb=col[2](b);if(va==null&&vb==null)return 0;if(va==null)return 1;if(vb==null)return -1;return(typeof va==="number"&&typeof vb==="number"?va-vb:String(va).localeCompare(String(vb)))*(bbSortAsc?1:-1);});
  $("bbTbody").replaceChildren(...sorted.map(b=>{const tr=el("tr");[b.label&&b.label!==b.model?`${b.label} (${b.model})`:b.model,bbHostShape(b),verNorm(b.server_version),fmt(b.c1_tps,1),fmt(b.c2_tps,1),fmt(b.c4_tps,1),fmt(b.c8_tps,1),b.c8_ttft_ms==null?"—":`${fmt(b.c8_ttft_ms,0)} ms`,fmt(b.pp32k_tps,0),fmt(b.pp128k_tps,0)].forEach(v=>tr.appendChild(el("td",{},v)));return tr;}));
}
const KV_DEPTHS=[32768,65536,131072,200000,262144,524288,1048576];
const kvOnlyModels=[...new Set(KV.map(k=>String(k.model)).filter(m=>!models.includes(m)&&!bbOnlyModels.includes(m)))].sort();
const kvCol=k=>{const p=curTheme().pal,m=String(k.model),i=models.indexOf(m);if(i>=0)return p[i%p.length];const j=bbOnlyModels.indexOf(m);return j>=0?p[(models.length+j)%p.length]:p[(models.length+bbOnlyModels.length+Math.max(0,kvOnlyModels.indexOf(m)))%p.length];};
const kvHostShape=k=>[k.host||"unknown",k.shape||""].filter(Boolean).join(" / "),kvKey=k=>[k.model,k.host||"unknown",verNorm(k.server_version),k.shape||""].join("\\0");
const KV_COLS=[["model","Model",k=>k.model],["hs","Host / Shape",kvHostShape],["server_version","Version",k=>verNorm(k.server_version)],["kv_max_tokens","KV Pool",k=>k.kv_max_tokens],["max_num_seqs","Max Seqs",k=>k.max_num_seqs],["max_model_len","Max Window",k=>k.max_model_len],["s128","@128k",k=>sessionsAtCtx(k,131072)],["s200","@200k",k=>sessionsAtCtx(k,200000)],["s256","@256k",k=>sessionsAtCtx(k,262144)],["ctx_full","Ctx @ Full c",ctxAtFullC]];
let kvSortKey="s200",kvSortAsc=false,kvPinned=null,kvHover=null,kvSeriesMap=new Map(),kvLegendMap=new Map(),kvRowMap=new Map();
function applyKVFocus(){
  const act=kvHover||kvPinned,hiBg=curTheme().surface1;
  kvSeriesMap.forEach(({g,pl},key)=>{const hi=!act||key===act;g.setAttribute("opacity",hi?"1":"0.14");if(pl){pl.setAttribute("stroke-width",act&&key===act?"3.5":"1.8");pl.setAttribute("stroke-opacity",act&&key===act?"1":"0.6");}if(act&&key===act&&g.parentNode&&g.parentNode.lastChild!==g)g.parentNode.appendChild(g);});
  kvLegendMap.forEach(({g,txt},key)=>{g.setAttribute("opacity",!act||key===act?"1":"0.14");txt.setAttribute("font-weight",act&&key===act?"bold":"normal");});
  kvRowMap.forEach((tr,key)=>{tr.style.background=act&&key===act?hiBg:"";});
}
if(KV.length){$("kvSection").style.display="block";KV_COLS.forEach(([k,lbl])=>{const th=el("th",{},lbl);th.onclick=()=>{kvSortAsc=kvSortKey===k?!kvSortAsc:false;kvSortKey=k;drawKV();};$("kvThead").appendChild(th);});}
if(!BB.length&&!KV.length)$("bbEmpty").style.display="block";
function drawKV(){
  if(!KV.length)return;
  const TH=curTheme(),sh=$("fShape").value,ver=$("fVer").value,tCtx=Number($("targetCtx").value)||200000,ksvg=$("kvChart");
  const kvList=KV.filter(k=>(!ver||verNorm(k.server_version)===ver)&&(!sh||shapeGroup(k.shape).toLowerCase()===sh.toLowerCase()));
  if(kvPinned&&!kvList.some(k=>kvKey(k)===kvPinned))kvPinned=null;
  kvHover=null;kvSeriesMap=new Map();kvLegendMap=new Map();kvRowMap=new Map();
  const versByModel=new Map();kvList.forEach(k=>{const m=String(k.model),s=versByModel.get(m)||new Set();s.add(verNorm(k.server_version));versByModel.set(m,s);});
  const sortedVersByModel=new Map([...versByModel.entries()].map(([m,s])=>[m,[...s].sort(cmpVer)]));
  const kvDash=k=>{const vs=sortedVersByModel.get(String(k.model))||[],idx=vs.indexOf(verNorm(k.server_version));return vs.length>1?BB_DASH[Math.max(0,idx)%BB_DASH.length]:"";};
  const kvLbl=k=>{const base=String(k.model),vs=sortedVersByModel.get(base)||[],v=verNorm(k.server_version);return vs.length>1&&v!=="unrecorded"?`${base} [${verShort(v)}]`:base;};
  const maxY=Math.max(1,...kvList.map(k=>k.max_num_seqs||0));
  ksvg.replaceChildren();
  const W=960,L=72,R=260,T=28,B=54,H=Math.max(440,T+B+kvList.length*19+24),pw=W-L-R,ph=H-T-B;
  ksvg.setAttribute("viewBox",`0 0 ${W} ${H}`);
  const kx=d=>{const idx=KV_DEPTHS.indexOf(d);return L+pw*(idx/(KV_DEPTHS.length-1));},ky=y=>T+ph*(1-Math.max(0,y)/maxY);
  const yStep=Math.max(1,Math.ceil(maxY/8));
  for(let yv=0;yv<=maxY;yv+=yStep){const y=ky(yv);ksvg.appendChild(el("line",{x1:L,y1:y,x2:L+pw,y2:y,stroke:TH.surface0},null,1));ksvg.appendChild(el("text",{x:L-8,y:y+4,"text-anchor":"end","font-size":11,fill:TH.subtext},yv,1));}
  if(maxY%yStep!==0){const y=ky(maxY);ksvg.appendChild(el("line",{x1:L,y1:y,x2:L+pw,y2:y,stroke:TH.surface0},null,1));ksvg.appendChild(el("text",{x:L-8,y:y+4,"text-anchor":"end","font-size":11,fill:TH.subtext},maxY,1));}
  KV_DEPTHS.forEach(d=>{const px=kx(d);ksvg.appendChild(el("line",{x1:px,y1:T,x2:px,y2:T+ph,stroke:TH.surface0,"stroke-opacity":0.65},null,1));ksvg.appendChild(el("text",{x:px,y:T+ph+18,"text-anchor":"middle","font-size":11,fill:TH.subtext},fmtCtx(d),1));});
  if(KV_DEPTHS.includes(tCtx)){const tx=kx(tCtx);ksvg.appendChild(el("line",{x1:tx,y1:T,x2:tx,y2:T+ph,stroke:TH.yellow,"stroke-width":2,"stroke-dasharray":"5,3"},null,1));ksvg.appendChild(el("text",{x:tx,y:T-8,"text-anchor":"middle","font-size":11,"font-weight":"bold",fill:TH.yellow},`Target ${fmtCtx(tCtx)}`,1));}
  ksvg.appendChild(el("line",{x1:L,y1:T+ph,x2:L+pw,y2:T+ph,stroke:TH.overlay},null,1));ksvg.appendChild(el("line",{x1:L,y1:T,x2:L,y2:T+ph,stroke:TH.overlay},null,1));
  ksvg.appendChild(el("text",{x:L+pw/2,y:H-12,"text-anchor":"middle","font-size":12,fill:TH.text},"Target Context Depth (tokens)",1));
  ksvg.appendChild(el("text",{x:18,y:T+ph/2,"text-anchor":"middle",transform:`rotate(-90 18 ${T+ph/2})`,"font-size":12,fill:TH.text},"Max Concurrent Sessions",1));
  const buckets=new Map();
  kvList.forEach(k=>{KV_DEPTHS.forEach(d=>{const s=sessionsAtCtx(k,d);if(s==null)return;const bk=`${d}\\0${s}`;(buckets.get(bk)||buckets.set(bk,[]).get(bk)).push(k);});});
  const seriesLayer=el("g",{},null,1);ksvg.appendChild(seriesLayer);
  kvList.forEach(k=>{const key=kvKey(k),c=kvCol(k),dash=kvDash(k),pts=KV_DEPTHS.map(d=>({d,s:sessionsAtCtx(k,d)})).filter(p=>p.s!=null),g=el("g",{opacity:"1"},null,1);let pl=null;if(pts.length>1){pl=el("polyline",{points:pts.map(p=>`${kx(p.d).toFixed(1)},${ky(p.s).toFixed(1)}`).join(" "),fill:"none",stroke:c,"stroke-width":1.8,"stroke-opacity":0.6},null,1);if(dash)pl.setAttribute("stroke-dasharray",dash);g.appendChild(pl);}const bytesTxt=k.kv_max_bytes?` (${(k.kv_max_bytes/1073741824).toFixed(1)} GiB)`:"",fullC=ctxAtFullC(k);pts.forEach(p=>{const bArr=buckets.get(`${p.d}\\0${p.s}`)||[k],m=bArr.length,idx=bArr.indexOf(k),dx=m>1?(idx-(m-1)/2)*Math.min(9,44/m):0,bx=kx(p.d),cx=Math.max(L+2,Math.min(L+pw-2,bx+dx)),cy=ky(p.s);if(Math.abs(dx)>6)g.appendChild(el("line",{x1:bx.toFixed(1),y1:cy.toFixed(1),x2:cx.toFixed(1),y2:cy.toFixed(1),stroke:c,"stroke-width":1,"stroke-opacity":0.45},null,1));const shared=m>1?`\\nShared at ${fmtCtx(p.d)} → ${p.s} sess (${m} models):\\n`+bArr.map(o=>`  \u2022 ${o.model} (${o.host||"unknown"}, ${fmtTok(o.kv_max_tokens)}, ${fmtTok(ctxAtFullC(o))}@c${o.max_num_seqs})`).join("\\n"):"",ci=el("circle",{cx:cx.toFixed(1),cy:cy.toFixed(1),r:4.5,fill:c,stroke:TH.mantle,"stroke-width":1.5,style:"cursor:pointer"},null,1),info=`model: ${k.model}\\nhost/shape: ${kvHostShape(k)}\\nversion: ${verNorm(k.server_version)}\\ndepth: ${fmtCtx(p.d)} → ${p.s} concurrent sessions\\npool: ${fmtTok(k.kv_max_tokens)} tokens${bytesTxt}\\nmax_num_seqs: ${k.max_num_seqs} | max_model_len: ${fmtCtx(k.max_model_len)} | kv_dtype: ${k.kv_dtype||"—"}\\nctx @ full c: ${fmtTok(fullC)}${shared}`;bindTip(ci,info);ci.addEventListener("mouseenter",()=>{kvHover=key;applyKVFocus();});ci.addEventListener("mouseleave",()=>{kvHover=null;applyKVFocus();});ci.onclick=()=>{kvPinned=kvPinned===key?null:key;applyKVFocus();};g.appendChild(ci);});seriesLayer.appendChild(g);kvSeriesMap.set(key,{g,pl});});
  const lx=L+pw+16;ksvg.appendChild(el("text",{x:lx,y:T+8,"font-size":12,"font-weight":"bold",fill:TH.text},"Model",1));
  kvList.forEach((k,i)=>{const key=kvKey(k),ly=T+26+i*19,c=kvCol(k),dash=kvDash(k),lg=el("g",{style:"cursor:pointer"},null,1),hit=el("rect",{x:lx-2,y:ly-9,width:R-18,height:18,fill:"transparent"},null,1),ln=el("line",{x1:lx,y1:ly,x2:lx+14,y2:ly,stroke:c,"stroke-width":2.5},null,1),txt=el("text",{x:lx+20,y:ly+4,"font-size":11,fill:TH.text},kvLbl(k).slice(0,32),1);if(dash)ln.setAttribute("stroke-dasharray",dash);lg.appendChild(hit);lg.appendChild(ln);lg.appendChild(txt);lg.onmouseenter=()=>{kvHover=key;applyKVFocus();};lg.onmouseleave=()=>{kvHover=null;applyKVFocus();};lg.onclick=()=>{kvPinned=kvPinned===key?null:key;applyKVFocus();};ksvg.appendChild(lg);kvLegendMap.set(key,{g:lg,txt});});
  const col=KV_COLS.find(c=>c[0]===kvSortKey)||KV_COLS[7],sorted=[...kvList].sort((a,b)=>{const va=col[2](a),vb=col[2](b);if(va==null&&vb==null)return 0;if(va==null)return 1;if(vb==null)return -1;return(typeof va==="number"&&typeof vb==="number"?va-vb:String(va).localeCompare(String(vb)))*(kvSortAsc?1:-1);});
  $("kvTbody").replaceChildren(...sorted.map(k=>{const key=kvKey(k),tr=el("tr",{style:"cursor:pointer"});[k.model,kvHostShape(k),verNorm(k.server_version),fmtTok(k.kv_max_tokens),String(k.max_num_seqs),fmtCtx(k.max_model_len),fmt(sessionsAtCtx(k,131072),0),fmt(sessionsAtCtx(k,200000),0),fmt(sessionsAtCtx(k,262144),0),fmtTok(ctxAtFullC(k))].forEach(v=>tr.appendChild(el("td",{},v)));tr.onmouseenter=()=>{kvHover=key;applyKVFocus();};tr.onmouseleave=()=>{kvHover=null;applyKVFocus();};tr.onclick=()=>{kvPinned=kvPinned===key?null:key;applyKVFocus();};kvRowMap.set(key,tr);return tr;}));
  applyKVFocus();
}
const TCO_COLS=[["model","Model",r=>r.model],["hs","Host / Shape",r=>`${r.host} / ${r.shape||"—"}`],["ver","Version",r=>r.server_version],["score","Score",r=>r.y_score],["wall","Wall Time",r=>r.x_seconds],["wh","Energy (Wh)",r=>r.energy_wh],["elec","Elec (€)",r=>r.elec_cost],["hw","HW Amort (€)",r=>r.hw_cost],["tco","Total TCO (€)",r=>r.tco_total],["per1m","€/1M tok",r=>r.tco_per_1m]];
let tcoSortKey="tco",tcoSortAsc=true;
TCO_COLS.forEach(([k,lbl])=>{const th=el("th",{},lbl);th.onclick=()=>{tcoSortAsc=tcoSortKey===k?!tcoSortAsc:k==="tco"||k==="per1m";tcoSortKey=k;drawAbout();};$("aboutTcoHead").appendChild(th);});
function drawAmort(cfg,runs){
  const TH=curTheme(),asvg=$("amortChart"),shapeKey=$("amortShape").value||"tp4",metric=$("amortMetric").value||"total_hr";
  const pwInfo=shapePowerWatts(shapeKey,runs,cfg),loads=[...new Set([...AMORT_LOADS,Math.round(cfg.util)])].sort((a,b)=>a-b);
  const yOf=pt=>metric==="hw_hr"?pt.hwHourly:metric==="total_mo"?pt.totalMonthly:pt.totalHourly,isMo=metric==="total_mo";
  $("amortSub").textContent=`${pwInfo.label}: active ${Math.round(pwInfo.activeW)}W (${pwInfo.measured?"measured":"est."}) / idle ${Math.round(pwInfo.idleW)}W @ €${cfg.kwh.toFixed(2)}/kWh`;
  const series=loads.map(ld=>({ld,isCur:Math.abs(ld-cfg.util)<0.5,pts:AMORT_YEARS.map(yr=>amortPoint(shapeKey,yr,ld,cfg,pwInfo.activeW,pwInfo.idleW))}));
  const maxY=Math.max(0.05,...series.flatMap(s=>s.pts.map(yOf)))*1.12;
  asvg.replaceChildren();
  const W=960,H=400,L=76,R=230,T=28,B=52,pw=W-L-R,ph=H-T-B,minYr=AMORT_YEARS[0],maxYr=AMORT_YEARS[AMORT_YEARS.length-1];
  const ax=yr=>L+pw*((yr-minYr)/(maxYr-minYr)),ay=v=>T+ph*(1-Math.max(0,v)/(maxY||1));
  const fmtY=v=>isMo?`€${Math.round(v)}`:`€${v>=10?v.toFixed(1):v.toFixed(2)}`;
  for(let i=0;i<=5;i++){const v=maxY*(i/5),y=ay(v);asvg.appendChild(el("line",{x1:L,y1:y,x2:L+pw,y2:y,stroke:TH.surface0},null,1));asvg.appendChild(el("text",{x:L-8,y:y+4,"text-anchor":"end","font-size":11,fill:TH.subtext},fmtY(v),1));}
  AMORT_YEARS.forEach(yr=>{const px=ax(yr);asvg.appendChild(el("line",{x1:px,y1:T,x2:px,y2:T+ph,stroke:TH.surface0,"stroke-opacity":0.65},null,1));asvg.appendChild(el("text",{x:px,y:T+ph+18,"text-anchor":"middle","font-size":11,fill:TH.subtext},`${yr}y`,1));});
  if(cfg.years>=minYr&&cfg.years<=maxYr){const rx=ax(cfg.years);asvg.appendChild(el("line",{x1:rx,y1:T,x2:rx,y2:T+ph,stroke:TH.yellow,"stroke-width":2,"stroke-dasharray":"5,3"},null,1));asvg.appendChild(el("text",{x:rx,y:T-8,"text-anchor":"middle","font-size":11,"font-weight":"bold",fill:TH.yellow},`Horizon ${cfg.years}y`,1));}
  asvg.appendChild(el("line",{x1:L,y1:T+ph,x2:L+pw,y2:T+ph,stroke:TH.overlay},null,1));asvg.appendChild(el("line",{x1:L,y1:T,x2:L,y2:T+ph,stroke:TH.overlay},null,1));
  asvg.appendChild(el("text",{x:L+pw/2,y:H-12,"text-anchor":"middle","font-size":12,fill:TH.text},"Amortization Horizon (years)",1));
  asvg.appendChild(el("text",{x:18,y:T+ph/2,"text-anchor":"middle",transform:`rotate(-90 18 ${T+ph/2})`,"font-size":12,fill:TH.text},isMo?"Monthly Cost (€/mo)":(metric==="hw_hr"?"HW Amortization (€/active hr)":"Total Rate (€/active hr)"),1));
  series.forEach((s,idx)=>{const c=TH.pal[idx%TH.pal.length],sw=s.isCur?3.2:1.8,op=s.isCur?1:0.78;asvg.appendChild(el("polyline",{points:s.pts.map(pt=>`${ax(pt.years).toFixed(1)},${ay(yOf(pt)).toFixed(1)}`).join(" "),fill:"none",stroke:c,"stroke-width":sw,"stroke-opacity":op},null,1));s.pts.forEach(pt=>{const ci=el("circle",{cx:ax(pt.years).toFixed(1),cy:ay(yOf(pt)).toFixed(1),r:s.isCur?5.5:4.2,fill:c,stroke:TH.mantle,"stroke-width":1.5},null,1),info=`Shape: ${pwInfo.label} | Load: ${pt.loadPct}% (${(24*pt.loadPct/100).toFixed(1)} h/day) | Horizon: ${pt.years}y\\nHW Amort: €${pt.hwHourly.toFixed(3)}/active hr (€${pt.hwMonthly.toFixed(2)}/mo)\\nElectricity (active ${Math.round(pwInfo.activeW)}W / idle ${Math.round(pwInfo.idleW)}W): €${pt.elecPerActiveHr.toFixed(3)}/active hr (€${pt.elecMonthly.toFixed(2)}/mo @ €${cfg.kwh.toFixed(2)}/kWh)\\nTotal Cost: €${pt.totalHourly.toFixed(3)}/active hr (€${pt.totalMonthly.toFixed(2)}/mo)`;bindTip(ci,info);asvg.appendChild(ci);});});
  const lx=L+pw+16;asvg.appendChild(el("text",{x:lx,y:T+8,"font-size":12,"font-weight":"bold",fill:TH.text},"Load (% util)",1));
  series.forEach((s,idx)=>{const ly=T+28+idx*21,c=TH.pal[idx%TH.pal.length];asvg.appendChild(el("line",{x1:lx,y1:ly,x2:lx+16,y2:ly,stroke:c,"stroke-width":s.isCur?3.2:2},null,1));asvg.appendChild(el("text",{x:lx+22,y:ly+4,"font-size":11,"font-weight":s.isCur?"bold":"normal",fill:s.isCur?TH.yellow:TH.text},`${s.ld}% (${(24*s.ld/100).toFixed(1)}h/d)${s.isCur?" (active)":""}`,1));});
}
function drawAbout(){
  const cfg=readCostCfg(),tCtx=Number($("targetCtx").value)||200000,runs=buildRunRollups(cfg,tCtx);
  const validTasks=new Set((D.points||[]).filter(p=>p.is_final&&p.valid!==false).map(p=>taskKey(p.suite,p.task,p.mode))).size;
  const topRun=[...runs].filter(r=>r.y_score!=null).sort((a,b)=>b.y_score-a.y_score)[0];
  const tp4Runs=runs.filter(r=>String(r.host).toLowerCase()==="radiance"&&shapeGroup(r.shape).toLowerCase()==="tp4");
  const fastTp4=[...tp4Runs].filter(r=>r.x_seconds!=null).sort((a,b)=>a.x_seconds-b.x_seconds)[0];
  const tp4Pw=shapePowerWatts("tp4",runs,cfg),tp2Pw=shapePowerWatts("tp2",runs,cfg),tp4Pt=amortPoint("tp4",cfg.years,cfg.util,cfg,tp4Pw.activeW,tp4Pw.idleW),tp2Pt=amortPoint("tp2",cfg.years,cfg.util,cfg,tp2Pw.activeW,tp2Pw.idleW);
  $("hdrSub").textContent=`${runs.length} runs \u2022 ${validTasks} tasks`;
  const mkKpi=(lbl,val,sub)=>{const d=el("div",{class:"kpi"});d.appendChild(el("div",{class:"k-lbl"},lbl));d.appendChild(el("div",{class:"k-val"},val));d.appendChild(el("div",{class:"k-sub"},sub));return d;};
  $("aboutKpis").replaceChildren(
    mkKpi("Model Runs",String(runs.length),`${models.length} distinct models`),
    mkKpi("Valid Tasks",String(validTasks),`${(D.points||[]).filter(p=>p.is_final&&p.valid!==false).length} final evaluations`),
    mkKpi("Top Overall",topRun?topRun.model:"—",topRun?`Score ${fmt(topRun.y_score)} (${topRun.all.sol}/${topRun.all.n} solved)`:"No scored runs"),
    mkKpi("Fastest TP4",fastTp4?fastTp4.model:"—",fastTp4?`${fmtDur(fastTp4.x_seconds)} total | c1=${fmt(fastTp4.bb_c1_tps,0)} tok/s`:"No TP4 runs"),
    mkKpi("Amortization Rate",`€${tp4Pt.hwHourly.toFixed(2)}/hr TP4 \u00b7 €${tp2Pt.hwHourly.toFixed(2)}/hr TP2`,`${cfg.years}y @ ${cfg.util}% (${(24*cfg.util/100).toFixed(1)}h/d) | €${tp4Pt.hwMonthly.toFixed(0)}/mo TP4`),
    mkKpi("Est. Monthly Electricity",`€${tp4Pt.elecMonthly.toFixed(2)}/mo TP4`,`TP2 €${tp2Pt.elecMonthly.toFixed(2)}/mo | €${cfg.kwh.toFixed(2)}/kWh`),
  );
  drawAmort(cfg,runs);
  const rateRows=[
    ["Radiance TP4 (4/4 GPUs)",{host:"radiance",shape:"tp4"}],
    ["Radiance TP2 (2/4 GPUs)",{host:"radiance",shape:"tp2"}],
    ["Radiance TP1 (1/4 GPU)",{host:"radiance",shape:"tp1"}],
    ["Strata (1\u00d7 4070 Ti S)",{host:"strata",shape:"solo"}],
    ["Basalt (1\u00d7 RTX 5060)",{host:"basalt",shape:"solo"}],
  ];
  $("aboutRatesBody").replaceChildren(...rateRows.map(([lbl,sample])=>{const r=computeTco(sample,cfg),tr=el("tr"),name=r.allocated_capex===0?`${lbl} (paid off)`:lbl;[name,`${Math.round(r.gpu_share*100)}%`,`€${r.allocated_capex.toFixed(0)}`,`€${r.monthly_capex.toFixed(2)}`,`€${r.hw_hourly.toFixed(3)}`,Math.round(r.active_hours).toLocaleString()].forEach(v=>tr.appendChild(el("td",{},v)));return tr;}));
  const col=TCO_COLS.find(c=>c[0]===tcoSortKey)||TCO_COLS[8],sorted=[...runs].sort((a,b)=>{const va=col[2](a),vb=col[2](b);if(va==null&&vb==null)return 0;if(va==null)return 1;if(vb==null)return -1;return(typeof va==="number"&&typeof vb==="number"?va-vb:String(va).localeCompare(String(vb)))*(tcoSortAsc?1:-1);});
  $("aboutTcoBody").replaceChildren(...sorted.map(r=>{const tr=el("tr");[r.model,`${r.host} / ${r.shape||"—"}`,r.server_version,fmt(r.y_score),fmtDur(r.x_seconds),fmt(r.energy_wh,1),fmtEur(r.elec_cost),fmtEur(r.hw_cost),fmtEur(r.tco_total),fmtEur(r.tco_per_1m)].forEach(v=>tr.appendChild(el("td",{},v)));return tr;}));
  const metaBoxes=[],fleet=META.fleet&&typeof META.fleet==="object"?META.fleet:{};
  if(Object.keys(fleet).length){Object.entries(fleet).forEach(([k,v])=>{const b=el("div",{class:"meta-box"});b.appendChild(el("h3",{},k));if(v&&typeof v==="object"&&!Array.isArray(v)){Object.entries(v).forEach(([fk,fv])=>{const p=el("div");p.appendChild(el("strong",{},`${fk}: `));p.appendChild(document.createTextNode(Array.isArray(fv)?fv.join(", "):String(fv)));b.appendChild(p);});}else b.appendChild(el("div",{},String(v)));metaBoxes.push(b);});}else{[["Radiance","4-GPU multi-tenant inference node supporting TP4 (4/4), TP2 (2/4), and TP1 (1/4) deployments with isolated per-card power metering."],["Strata & Basalt","Single-GPU workstation (4070 Ti Super) and portable RTX 5060 baseline hosts for local cost/latency comparisons."]].forEach(([t,d])=>{const b=el("div",{class:"meta-box"});b.appendChild(el("h3",{},t));b.appendChild(el("div",{},d));metaBoxes.push(b);});}
  const meth=el("div",{class:"meta-box"});meth.appendChild(el("h3",{},"Benchmark & TCO Methodology"));meth.appendChild(el("div",{},"27-task suite spanning Engineering (19 coding/spec/polyglot/real-issue tasks) and PM (8 WorkBench & meeting synthesis tasks). Energy uses isolated GPU Wh (plus optional platform overhead scaled by GPU share). CapEx amortizes linearly across active hours (years \u00d7 365.25 \u00d7 24 \u00d7 utilization%) and splits by TP GPU share (TP4=100%, TP2=50%, TP1=25%)."));metaBoxes.push(meth);
  $("aboutMeta").replaceChildren(...metaBoxes);
}
let modelPillFilter={kind:null,val:null};
function drawModels(){
  const cfg=readCostCfg(),tCtx=Number($("targetCtx").value)||200000,tCtxLbl=fmtCtx(tCtx),runs=buildRunRollups(cfg,tCtx),seen=new Set(runs.map(r=>`${String(r.model).toLowerCase()}\\0${String(r.host).toLowerCase()}\\0${verNorm(r.server_version).toLowerCase()}`));
  const extras=[];[...KV,...BB].forEach(x=>{const m=String(x.model||x.label||""),h=String(x.host||"unknown"),v=verNorm(x.server_version),key=`${m.toLowerCase()}\\0${h.toLowerCase()}\\0${v.toLowerCase()}`;if(!m||seen.has(key))return;seen.add(key);const base=withKV(withBB({model:m,host:h,server_version:v,shape:x.shape||""}),tCtx);extras.push({...base,...computeTco(base,cfg),all:{n:0,sol:0,sc:null},eng:{n:0,sol:0,sc:null},pm:{n:0,sol:0,sc:null},y_score:null,kv:kvFor(base),bb:bbFor(base),capOnly:true});});
  const cards=[...runs,...extras];
  const byMH=new Map();runs.forEach(r=>{const k=`${r.model}\\0${r.host}`;(byMH.get(k)||byMH.set(k,[]).get(k)).push(r);});
  const prevMap=new Map();byMH.forEach(arr=>{if(arr.length<2)return;arr.sort((a,b)=>cmpVer(a.server_version,b.server_version));for(let i=1;i<arr.length;i++)if(verNorm(arr[i].server_version)!==verNorm(arr[i-1].server_version))prevMap.set(arr[i],arr[i-1]);});
  const hosts=[...new Set(cards.map(c=>c.host).filter(Boolean))].sort(),shapes=[...new Set(cards.map(c=>shapeGroup(c.shape)).filter(s=>s&&s!=="unrecorded"))].sort(),vers=[...new Set(cards.map(c=>c.server_version))].sort(cmpVer);
  const pills=[el("button",{class:`pill${!modelPillFilter.kind?" active":""}`,type:"button"},"All")];
  pills[0].onclick=()=>{modelPillFilter={kind:null,val:null};drawModels();};
  const addPills=(kind,vals,pfx)=>vals.forEach(v=>{const act=modelPillFilter.kind===kind&&modelPillFilter.val===v,b=el("button",{class:`pill${act?" active":""}`,type:"button"},`${pfx}${v}`);b.onclick=()=>{modelPillFilter=act?{kind:null,val:null}:{kind,val:v};drawModels();};pills.push(b);});
  addPills("host",hosts,"host:");addPills("shape",shapes,"shape:");addPills("ver",vers,"v:");
  $("modelPills").replaceChildren(...pills);
  const q=$("modelSearch").value.trim().toLowerCase(),mMeta=META.models&&typeof META.models==="object"?META.models:{};
  const filtered=cards.filter(c=>{if(modelPillFilter.kind==="host"&&c.host!==modelPillFilter.val)return false;if(modelPillFilter.kind==="shape"&&shapeGroup(c.shape).toLowerCase()!==modelPillFilter.val.toLowerCase())return false;if(modelPillFilter.kind==="ver"&&c.server_version!==modelPillFilter.val)return false;if(!q)return true;const mm=mMeta[c.model]||{},hay=[c.model,c.host,c.shape,c.server_version,mm.family,mm.quant,mm.params,mm.notes,...(mm.tags||[])].join(" ").toLowerCase();return hay.includes(q);}).sort((a,b)=>(b.y_score??-1)-(a.y_score??-1)||a.model.localeCompare(b.model));
  $("modelCards").replaceChildren(...filtered.map(c=>{const mm=mMeta[c.model]||{},card=el("div",{class:"mcard"}),hd=el("div",{class:"mcard-hd"}),ttl=el("div",{class:"mcard-title"});ttl.appendChild(el("span",{class:"dot",style:`background:${colOf(c.model)}`}));ttl.appendChild(document.createTextNode(c.model));hd.appendChild(ttl);const bgs=el("div",{class:"badges"});bgs.appendChild(el("span",{class:"badge shp"},`${c.host}${c.shape?` / ${c.shape}`:""}`));bgs.appendChild(el("span",{class:"badge ver"},verShort(c.server_version)));if(c.capOnly)bgs.appendChild(el("span",{class:"badge"},"Capacity/Bench only"));const prev=prevMap.get(c);if(prev&&c.y_score!=null&&prev.y_score!=null){const ds=c.y_score-prev.y_score;bgs.appendChild(el("span",{class:`badge ${ds>=0?"pos":"neg"}`},`\u0394 vs ${verShort(prev.server_version)}: ${ds>=0?"+":""}${fmt(ds,1)}`));}hd.appendChild(bgs);card.appendChild(hd);
  const metaParts=[mm.family,mm.params,mm.quant].filter(Boolean);if(metaParts.length||(mm.tags&&mm.tags.length)){const mb=el("div",{class:"badges"});metaParts.forEach(t=>mb.appendChild(el("span",{class:"badge"},t)));(mm.tags||[]).forEach(t=>mb.appendChild(el("span",{class:"badge"},`#${t}`)));card.appendChild(mb);}
  if(mm.notes)card.appendChild(el("div",{class:"mnotes"},mm.notes));
  if(!c.capOnly){const trk=el("div",{class:"bar-track"});trk.appendChild(el("div",{class:"bar-fill",style:`width:${Math.max(0,Math.min(100,c.y_score||0)).toFixed(1)}%`}));card.appendChild(trk);const sb=el("div",{class:"badges"});sb.appendChild(el("span",{class:"badge"},`All ${c.all.sol}/${c.all.n} (${fmt(c.all.sc,1)}%)`));if(c.eng.n)sb.appendChild(el("span",{class:"badge"},`Eng ${c.eng.sol}/${c.eng.n} (${fmt(c.eng.sc,1)}%)`));if(c.pm.n)sb.appendChild(el("span",{class:"badge"},`PM ${c.pm.sol}/${c.pm.n} (${fmt(c.pm.sc,1)}%)`));card.appendChild(sb);}
  const grid=el("div",{class:"kv-mini"}),addM=(k,v)=>{const r=el("div");r.appendChild(el("span",{},k));r.appendChild(el("b",{},v));grid.appendChild(r);};
  addM("Wall",fmtDur(c.x_seconds));addM("Tokens",fmtTok(c.total_tokens));addM("BB c=1",c.bb_c1_tps!=null?`${fmt(c.bb_c1_tps,1)} t/s`:"—");addM("BB c=8",c.bb_c8_tps!=null?`${fmt(c.bb_c8_tps,1)} t/s`:"—");addM("c=8 TTFT",c.bb&&c.bb.c8_ttft_ms!=null?`${fmt(c.bb.c8_ttft_ms,0)} ms`:"—");addM("128k PP",c.bb_pp128k_tps!=null?`${fmt(c.bb_pp128k_tps,0)} t/s`:"—");addM("KV Pool",fmtTok(c.kv_max_tokens));addM(`@${tCtxLbl}`,c.kv_sessions_at_ctx!=null?`${c.kv_sessions_at_ctx} sess`:"—");addM("Full c",c.kv_ctx_full_c!=null?`${fmtTok(c.kv_ctx_full_c)}@c${c.kv_max_seqs}`:"—");addM("KV dtype",c.kv&&c.kv.kv_dtype?c.kv.kv_dtype:"—");addM("Energy",c.energy_wh!=null?`${fmt(c.energy_wh,1)} Wh`:"—");addM("Elec",fmtEur(c.elec_cost));addM("HW Amort",fmtEur(c.hw_cost));addM("Total TCO",fmtEur(c.tco_total));addM("€/1M tok",fmtEur(c.tco_per_1m));card.appendChild(grid);return card;}));
}
let costOpen=false,activeTab="suite";
const syncCostDrawer=()=>{const show=costOpen||activeTab==="about";$("costPanel").style.display=show?"block":"none";$("costDrawerBtn").classList.toggle("active",show);};
const VALID_TABS=["about","suite","betterbench","models"];
function setTab(name,pushHash=true){
  const t=VALID_TABS.includes(name)?name:"suite";activeTab=t;
  document.querySelectorAll(".tab").forEach(b=>b.classList.toggle("active",b.dataset.tab===t));
  VALID_TABS.forEach(k=>$(`tab-${k}`).classList.toggle("active",k===t));
  syncCostDrawer();
  if(pushHash){try{history.replaceState(null,"",`#${t}`);}catch(_){location.hash=t;}}
  if(t==="about")drawAbout();else if(t==="suite")draw();else if(t==="betterbench"){drawBB();drawKV();}else if(t==="models")drawModels();
}
function renderAll(){renderCostSummary();drawAbout();draw();drawBB();drawKV();drawModels();}
function applyTheme(name,redraw=true){const t=name==="tokyonight"?"tokyonight":"mocha";document.documentElement.dataset.theme=t;$("themeSel").value=t;try{localStorage.setItem("mrc_theme",t);}catch(_){}if(redraw)renderAll();}
document.querySelectorAll(".tab").forEach(b=>{b.onclick=()=>setTab(b.dataset.tab);});
window.addEventListener("hashchange",()=>{const h=location.hash.replace(/^#/,"");if(VALID_TABS.includes(h)&&h!==activeTab)setTab(h,false);});
$("themeSel").onchange=()=>$("themeSel").value&&applyTheme($("themeSel").value,true);
$("costDrawerBtn").onclick=()=>{if(activeTab==="about"){costOpen=!($("costPanel").style.display!=="none");$("costPanel").style.display=costOpen?"block":"none";$("costDrawerBtn").classList.toggle("active",costOpen);}else{costOpen=!costOpen;syncCostDrawer();}};
$("costReset").onclick=()=>{const map={costBase:COST_DEF.base,costGpu:COST_DEF.gpu,costKwh:COST_DEF.kwh,costYears:COST_DEF.years,costUtil:COST_DEF.util,costStrata:COST_DEF.strata,costBasalt:COST_DEF.basalt,costOverheadW:COST_DEF.overheadW};Object.entries(map).forEach(([id,v])=>{$(id).value=String(v);});renderAll();};
["costBase","costGpu","costKwh","costYears","costUtil","costStrata","costBasalt","costOverheadW"].forEach(id=>{const n=$(id);n.addEventListener("input",renderAll);n.addEventListener("change",renderAll);});
const syncSelects=(a,b,fn)=>{a.onchange=()=>{b.value=a.value;fn();};b.onchange=()=>{a.value=b.value;fn();};};
syncSelects($("fShape"),$("bbShape"),()=>{draw();drawBB();drawKV();});
syncSelects($("fVer"),$("bbVer"),()=>{draw();drawBB();drawKV();});
syncSelects($("targetCtx"),$("bbTargetCtx"),()=>{draw();drawKV();drawModels();});
$("fWf").onchange=()=>{syncSuites();draw();};["xAxis","logX","hideSmoke","showVerLinks","fSuite","fHost","fView"].forEach(id=>$(id).onchange=draw);$("bbMode").onchange=drawBB;$("modelSearch").oninput=drawModels;$("amortShape").onchange=drawAbout;$("amortMetric").onchange=drawAbout;
try{const saved=localStorage.getItem("mrc_theme");if(saved==="mocha"||saved==="tokyonight")applyTheme(saved,false);}catch(_){}
const initHash=location.hash.replace(/^#/,"");renderAll();setTab(VALID_TABS.includes(initHash)?initHash:"suite",false);
</script></body></html>"""


def render_interactive_scatter(
    summary: dict[str, Any],
    path: Path,
    *,
    betterbench: list[dict[str, Any]] | None = None,
    kv_capacity: list[dict[str, Any]] | None = None,
    model_metadata: dict[str, Any] | None = None,
) -> None:
    """Write a self-contained offline interactive scatter HTML report."""
    payload = dict(summary)
    if betterbench is not None:
        payload["betterbench"] = betterbench
    if kv_capacity is not None:
        payload["kv_capacity"] = kv_capacity
    if model_metadata is not None:
        payload["model_metadata"] = model_metadata
    path.write_text(_SCATTER_HTML.replace("__DATA__", _safe_json(payload)), encoding="utf-8")


def _parse_key_value_map(
    parser: argparse.ArgumentParser,
    specs: list[str] | None,
    flag_name: str,
) -> tuple[dict[str, str], str | None]:
    by_key: dict[str, str] = {}
    default_val: str | None = None
    for spec in specs or ():
        if "=" in spec:
            key, val = (part.strip() for part in spec.split("=", 1))
            if not key or not val:
                parser.error(f"invalid {flag_name} spec: {spec}")
            if key in by_key:
                parser.error(f"duplicate {flag_name} key: {key}")
            by_key[key] = val
        else:
            val = spec.strip()
            if not val:
                parser.error(f"invalid {flag_name} spec: {spec}")
            if default_val is not None:
                parser.error(f"duplicate bare {flag_name} default")
            default_val = val
    return by_key, default_val


def _apply_record_maps(
    records: list[tuple[Path, dict[str, Any]]],
    *,
    run_id_map: Mapping[str, str],
    default_run_id: str | None,
    execution_mode_map: Mapping[str, str],
    default_execution_mode: str | None,
) -> None:
    if not (run_id_map or default_run_id or execution_mode_map or default_execution_mode):
        return
    for _path, doc in records:
        orig_run = str(doc.get("run_id") or "unrecorded")
        host = str(doc.get("host") or "unrecorded")
        model = str(doc.get("model") or "unknown")
        keys = (orig_run, f"{host}/{model}", model, host)
        if run_id_map or default_run_id is not None:
            mapped_run = next((run_id_map[k] for k in keys if k in run_id_map), default_run_id)
            if mapped_run is not None:
                doc["run_id"] = mapped_run
        if execution_mode_map or default_execution_mode is not None:
            mapped_mode = next(
                (execution_mode_map[k] for k in keys if k in execution_mode_map),
                default_execution_mode,
            )
            if mapped_mode is not None:
                doc["execution_mode"] = mapped_mode


def _parse_public_fleet_hosts(
    parser: argparse.ArgumentParser,
    specs: list[str] | None,
) -> frozenset[str]:
    if not specs:
        return _DEFAULT_PUBLIC_FLEET_HOSTS
    out: set[str] = set()
    for raw in specs:
        stripped = raw.strip()
        norm = stripped.lower()
        clean = _sanitize_free_text(
            stripped,
            scrub_secrets=True,
            redact_pattern=None,
            redact_tasks={},
        )
        if (
            not stripped
            or norm in _SENSITIVE_KEYS
            or not _PUBLIC_FLEET_KEY_RE.match(stripped)
            or clean != stripped
        ):
            parser.error(f"invalid --public-fleet-host value: {raw!r}")
        out.add(norm)
    return frozenset(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--planned-manifest", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--mode")
    parser.add_argument("--suite")
    parser.add_argument("--task")
    parser.add_argument("--host")
    parser.add_argument("--execution-mode")
    parser.add_argument("--server-version")
    parser.add_argument("--betterbench-dir", type=Path)
    parser.add_argument("--kv-capacity-json", type=Path)
    parser.add_argument("--model-metadata-json", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--public-fleet-host", action="append", default=None)
    parser.add_argument("--redact-task", action="append", default=None)
    parser.add_argument("--run-id-map", action="append", default=None)
    parser.add_argument("--execution-mode-map", action="append", default=None)
    summarize_scores.add_vm_cli_args(parser)
    args = parser.parse_args(argv)
    summarize_scores.validate_cli_options(parser, args)
    redact_tasks: dict[str, str] = {}
    for spec in args.redact_task or ():
        if "=" not in spec:
            parser.error(f"invalid --redact-task spec: {spec}")
        old_task, new_task = (part.strip() for part in spec.split("=", 1))
        if not old_task or not new_task:
            parser.error(f"invalid --redact-task spec: {spec}")
        redact_tasks[old_task] = new_task
    run_id_map, default_run_id = _parse_key_value_map(parser, args.run_id_map, "--run-id-map")
    exec_mode_map, default_exec_mode = _parse_key_value_map(
        parser, args.execution_mode_map, "--execution-mode-map",
    )
    public_hosts = _parse_public_fleet_hosts(parser, args.public_fleet_host)
    records = summarize_scores.load_records(args.root)
    _apply_record_maps(
        records,
        run_id_map=run_id_map,
        default_run_id=default_run_id,
        execution_mode_map=exec_mode_map,
        default_execution_mode=default_exec_mode,
    )
    summary = summarize_scores.summarize(
        records,
        planned=summarize_scores.load_planned(args.planned_manifest),
        **summarize_scores.vm_kwargs_from_args(args),
    )

    def keeps(item: dict[str, Any]) -> bool:
        checks = (
            ("model", args.model),
            ("mode", args.mode),
            ("suite", args.suite),
            ("task", args.task),
            ("host", args.host),
            ("execution_mode", args.execution_mode),
            ("server_version", args.server_version),
        )
        return all(wanted is None or str(item.get(field)) == wanted for field, wanted in checks)

    summary["groups"] = [
        group
        for group in summary["groups"]
        if keeps(group)
        and (
            args.task is None
            or any(task.get("task") == args.task for task in group.get("tasks", []))
        )
    ]
    summary["points"] = [point for point in summary["points"] if keeps(point)]
    sv_by_key = getattr(args, "server_version_by_key", None)
    def_sv = getattr(args, "default_server_version", None)
    betterbench = (
        [
            item
            for item in load_betterbench_summaries(
                args.betterbench_dir,
                server_version_by_key=sv_by_key,
                default_server_version=def_sv,
            )
            if args.server_version is None or str(item.get("server_version")) == args.server_version
        ]
        if args.betterbench_dir is not None
        else None
    )
    kv_capacity = (
        [
            item
            for item in load_kv_capacity(
                args.kv_capacity_json,
                server_version_by_key=sv_by_key,
                default_server_version=def_sv,
            )
            if args.server_version is None or str(item.get("server_version")) == args.server_version
        ]
        if args.kv_capacity_json is not None
        else None
    )
    model_metadata = load_model_metadata(args.model_metadata_json) if args.model_metadata_json is not None else None
    redact_summary_tasks(summary, redact_tasks)
    if args.sanitize:
        sanitize_report_data(
            summary,
            betterbench=betterbench,
            kv_capacity=kv_capacity,
            model_metadata=model_metadata,
            redact_tasks=redact_tasks,
            public_fleet_hosts=public_hosts,
        )
    elif redact_tasks and isinstance(model_metadata, dict):
        _sanitize_metadata_in_place(
            model_metadata,
            scrub_secrets=False,
            redact_pattern=_redact_task_pattern(redact_tasks),
            redact_tasks=redact_tasks,
        )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "scores.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    flat_rows = [
        {
            "model": group["model"],
            "mode": group["mode"],
            "suite": group["suite"],
            "kind": group["kind"],
            "workflow": group.get("workflow"), "iterations": group.get("mean_iterations"), "total_tokens": group.get("total_tokens"),
            "energy_wh": group.get("energy_wh_total"), "cost_usd": group.get("cost_usd_total"), "cost": group.get("cost_total"), "cost_currency": group.get("cost_currency"),
            "host": group["host"],
            "execution_mode": group["execution_mode"],
            "server_version": group.get("server_version"),
            "flat_score": group["flat_score"],
            "strict_pass_rate": group["strict_pass_rate"],
            "valid_tasks": group["aggregate"]["valid_tasks"],
            "planned_tasks": group["aggregate"]["planned_tasks"],
            "coverage": group["aggregate"]["coverage"],
        }
        for group in summary["groups"]
    ]
    write_csv(
        args.out_dir / "flat-scores.csv",
        flat_rows,
        [
            "model",
            "mode",
            "suite",
            "kind",
            "workflow", "iterations", "total_tokens", "energy_wh", "cost_usd", "cost", "cost_currency",
            "host",
            "execution_mode",
            "server_version",
            "flat_score",
            "strict_pass_rate",
            "valid_tasks",
            "planned_tasks",
            "coverage",
        ],
    )
    write_csv(
        args.out_dir / "scatter-points.csv",
        summary["points"],
        [
            "model",
            "mode",
            "suite",
            "kind",
            "workflow",
            "host",
            "execution_mode",
            "server_version",
            "run_id",
            "task",
            "iteration",
            "x_seconds",
            "y_score",
            "timing_valid",
            "outcome",
            "pass",
            "integrity_ok",
            "is_final",
            "right_censored",
            "valid",
            "fixture_version",
            "prompt_sha256",
            "total_tokens", "turns", "energy_wh", "cost_usd", "cost", "cost_currency",
            "evidence",
        ],
    )
    render_flat(summary["groups"], args.out_dir / "flat-scores.svg")
    render_scatter(summary["points"], args.out_dir / "score-vs-time-scatter.svg")
    render_interactive_scatter(
        summary,
        args.out_dir / "scatter.html",
        betterbench=betterbench,
        kv_capacity=kv_capacity,
        model_metadata=model_metadata,
    )
    print(f"wrote {args.out_dir / 'flat-scores.svg'}, {args.out_dir / 'score-vs-time-scatter.svg'}, and {args.out_dir / 'scatter.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
