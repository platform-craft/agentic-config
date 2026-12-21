"""Render Tokyo Night / Catppuccin Mocha fleet graphics for quality-vs-delivery and role-chain data."""

from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

FONT = "DejaVu Sans, sans-serif"
MONO = "DejaVu Sans Mono, monospace"
PNG_ZOOM = "2"
PNG_TIMEOUT_SECONDS = 120

PCT_PERFECT = 99.5
PCT_STRONG = 66.0
PCT_MID = 49.5
MIN_Y_SPAN = 25.0
TIGHT_Y_SPAN = 50.0
MAX_PCT = 100

# Tokyo Night / Catppuccin Mocha dark palette
BG = "#1E1E2E"
MANTLE = "#181825"
SURFACE = "#24273A"
SURFACE2 = "#2A2D42"
BORDER = "#313244"
AXIS = "#585B70"
TEXT = "#CDD6F4"
SUBTEXT = "#A6ADC8"
MUTED = "#7F849C"

GREEN = "#A6E3A1"
TEAL = "#94E2D5"
BLUE = "#7AA2F7"
MAUVE = "#CBA6F7"
PEACH = "#FAB387"
ROSE = "#F38BA8"
YELLOW = "#F9E2AF"
SKY = "#74C7EC"

KIND_COLORS: dict[str, str] = {
    "local-radiance-tp4": TEAL,
    "local-radiance-tp2": MAUVE,
    "local-radiance-tp1": SKY,
    "local-radiance-split": MAUVE,
    "local-strata": ROSE,
    "local-basalt": PEACH,
    "api": BLUE,
}

KIND_LABELS: tuple[tuple[str, str, str], ...] = (
    ("Radiance TP4", TEAL, "local-radiance-tp4"),
    ("Radiance TP2", MAUVE, "local-radiance-tp2"),
    ("Radiance TP1", SKY, "local-radiance-tp1"),
    ("Strata (4070 Ti S)", ROSE, "local-strata"),
    ("Basalt (RTX 5060)", PEACH, "local-basalt"),
    ("OpenRouter Control", BLUE, "api"),
)

ROLE_ORDER: tuple[tuple[str, str], ...] = (
    ("architect", "Architect\n(3 tasks)"),
    ("impl-raw", "Impl / Fix\n(Raw)"),
    ("impl-steered", "Impl / Fix\n(Steered)"),
    ("reviewer", "Reviewer\n(3 tasks)"),
    ("review-defender", "Defender\n(2 tasks)"),
    ("documenter", "Documenter\n(2 tasks)"),
)


def _esc(val: object) -> str:
    return html.escape(str(val), quote=True)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _pct_color(pct: float) -> tuple[str, str]:
    """Return (fill_bg, text_fg) for a 0..100 score cell."""
    if pct >= PCT_PERFECT:
        return "#1E3A2F", GREEN
    if pct >= PCT_STRONG:
        return "#1C353D", TEAL
    if pct >= PCT_MID:
        return "#3B3322", YELLOW
    return "#3D222D", ROSE


def _kind_color(kind: str) -> str:
    return KIND_COLORS.get(kind, BLUE)


def _svg_wrap(width: int, height: int, body: list[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'<rect width="{width}" height="{height}" fill="{BG}"/>\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def _header(
    parts: list[str],
    width: int,
    title: str,
    subtitle: str,
    badge: str = "",
) -> None:
    parts.append(
        f'<text x="36" y="42" font-family="{FONT}" font-size="22" font-weight="700" fill="{TEXT}">'
        f"{_esc(title)}</text>",
    )
    parts.append(
        f'<text x="36" y="65" font-family="{FONT}" font-size="12.5" fill="{SUBTEXT}">'
        f"{_esc(subtitle)}</text>",
    )
    if badge:
        bw = max(140, len(badge) * 7 + 28)
        bx = width - 36 - bw
        parts.append(
            f'<rect x="{bx}" y="22" width="{bw}" height="28" rx="14" fill="{SURFACE}" stroke="{BORDER}"/>',
        )
        parts.append(
            f'<text x="{bx + bw / 2:.1f}" y="40" font-family="{FONT}" font-size="11.5" '
            f'font-weight="600" fill="{TEAL}" text-anchor="middle">{_esc(badge)}</text>',
        )


def _legend_row(parts: list[str], x0: int, y: int, kinds_present: set[str]) -> None:
    cx = x0
    for label, color, kind in KIND_LABELS:
        if kinds_present and kind not in kinds_present:
            continue
        parts.append(f'<circle cx="{cx + 6}" cy="{y - 4}" r="5" fill="{color}"/>')
        parts.append(
            f'<text x="{cx + 17}" y="{y}" font-family="{FONT}" font-size="11.5" fill="{SUBTEXT}">'
            f"{_esc(label)}</text>",
        )
        cx += 28 + len(label) * 7


def render_roles_svg(data: dict[str, Any]) -> str:
    """Render the 4-Role Chain Matrix (Architect / Reviewer / Defender / Documenter + To-Success metrics)."""
    rows: list[dict[str, Any]] = data.get("models", [])
    width = 1660
    row_h = 56
    top_y = 148
    height = top_y + max(1, len(rows)) * row_h + 76

    parts: list[str] = []
    _header(
        parts,
        width,
        data.get("title", "Agentic Role-Chain Evaluation"),
        data.get(
            "subtitle",
            "10 deterministic real-repo tasks (kjs, kotlin-frm, csharp_utils)  ·  Electricity €0.18/kWh  ·  TP4 rig capex €6,000",
        ),
        badge="REAL-REPO ROLE CHAIN",
    )
    kinds = {r.get("kind", "") for r in rows}
    _legend_row(parts, 36, 94, kinds)

    # Outer table card
    card_h = max(1, len(rows)) * row_h + 44
    parts.append(
        f'<rect x="28" y="{top_y - 44}" width="{width - 56}" height="{card_h}" rx="12" '
        f'fill="{MANTLE}" stroke="{BORDER}"/>',
    )

    # Column positions (6 workflow roles + summary metrics)
    col_model = 48
    role_xs = [390, 494, 598, 702, 806, 910]
    col_pass = 1045
    col_minp = 1152
    col_totm = 1244
    col_tps = 1336
    col_whp = 1434
    col_eurp = 1546

    # Header labels
    hdr_y = top_y - 18
    parts.append(
        f'<text x="{col_model}" y="{hdr_y}" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{MUTED}">MODEL / HOST</text>',
    )
    for (_rkey, rlabel), rx in zip(ROLE_ORDER, role_xs, strict=True):
        l1, l2 = rlabel.split("\n")
        parts.append(
            f'<text x="{rx}" y="{hdr_y - 8}" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{TEXT}" text-anchor="middle">{_esc(l1)}</text>',
        )
        parts.append(
            f'<text x="{rx}" y="{hdr_y + 7}" font-family="{FONT}" font-size="10" fill="{MUTED}" text-anchor="middle">{_esc(l2)}</text>',
        )
    metric_headers = [
        ("PASS\nRATE", col_pass),
        ("MIN /\nPASS", col_minp),
        ("TOTAL\nMIN", col_totm),
        ("DECODE\nTOK/S", col_tps),
        ("Wh /\nPASS", col_whp),
        ("€ / PASS\n(@ €0.18)", col_eurp),
    ]
    for mlabel, mx in metric_headers:
        l1, l2 = mlabel.split("\n")
        parts.append(
            f'<text x="{mx}" y="{hdr_y - 8}" font-family="{FONT}" font-size="11" font-weight="700" fill="{SUBTEXT}" text-anchor="middle">{_esc(l1)}</text>',
        )
        parts.append(
            f'<text x="{mx}" y="{hdr_y + 7}" font-family="{FONT}" font-size="10" fill="{MUTED}" text-anchor="middle">{_esc(l2)}</text>',
        )

    parts.append(
        f'<line x1="36" y1="{top_y}" x2="{width - 36}" y2="{top_y}" stroke="{BORDER}" stroke-width="1.2"/>',
    )

    for idx, row in enumerate(rows):
        ry = top_y + idx * row_h
        if idx % 2 == 1:
            parts.append(
                f'<rect x="30" y="{ry}" width="{width - 60}" height="{row_h}" fill="{SURFACE}" fill-opacity="0.38"/>',
            )
        color = _kind_color(row.get("kind", ""))
        parts.append(f'<rect x="36" y="{ry + 11}" width="4" height="{row_h - 22}" rx="2" fill="{color}"/>')

        # Model title + sublabel
        parts.append(
            f'<text x="{col_model}" y="{ry + 23}" font-family="{FONT}" font-size="13.5" font-weight="700" fill="{TEXT}">'
            f"{_esc(_clip(row['label'], 34))}</text>",
        )
        sub = row.get("sublabel", "")
        if row.get("note"):
            sub = f"{sub}  ·  {row['note']}"
        parts.append(
            f'<text x="{col_model}" y="{ry + 41}" font-family="{FONT}" font-size="10.8" fill="{MUTED}">'
            f"{_esc(_clip(sub, 48))}</text>",
        )

        # 6 role heatmap cells (including Impl/Bug-Fix Raw & Steered)
        roles = row.get("roles", {})
        for (rkey, _), rx in zip(ROLE_ORDER, role_xs, strict=True):
            rstat = roles.get(rkey, {})
            rp = int(rstat.get("passed", 0))
            rt = int(rstat.get("total", 0))
            if rt <= 0:
                parts.append(
                    f'<rect x="{rx - 44}" y="{ry + 10}" width="88" height="36" rx="8" fill="{SURFACE2}" stroke="{BORDER}" stroke-dasharray="3 2"/>',
                )
                parts.append(
                    f'<text x="{rx}" y="{ry + 32}" font-family="{FONT}" font-size="10.5" fill="{MUTED}" text-anchor="middle">pending</text>',
                )
                continue
            rpct = 100.0 * rp / rt
            bg_c, fg_c = _pct_color(rpct)
            sub_txt = rstat.get("tag") or f"{rpct:.0f}%"
            parts.append(
                f'<rect x="{rx - 44}" y="{ry + 10}" width="88" height="36" rx="8" fill="{bg_c}" stroke="{fg_c}" stroke-opacity="0.48"/>',
            )
            parts.append(
                f'<text x="{rx}" y="{ry + 27}" font-family="{FONT}" font-size="12.5" font-weight="700" fill="{fg_c}" text-anchor="middle">{rp}/{rt}</text>',
            )
            parts.append(
                f'<text x="{rx}" y="{ry + 41}" font-family="{FONT}" font-size="9.5" fill="{SUBTEXT}" text-anchor="middle">{_esc(sub_txt)}</text>',
            )

        # Overall pass rate pill
        passed = int(row.get("passed", 0))
        total = int(row.get("total", 10))
        pct = (100.0 * passed / total) if total else 0.0
        pbg, pfg = _pct_color(pct)
        parts.append(
            f'<rect x="{col_pass - 42}" y="{ry + 11}" width="84" height="32" rx="16" fill="{pbg}" stroke="{pfg}" stroke-opacity="0.6"/>',
        )
        parts.append(
            f'<text x="{col_pass}" y="{ry + 31}" font-family="{FONT}" font-size="13" font-weight="700" fill="{pfg}" text-anchor="middle">{passed}/{total} ({pct:.0f}%)</text>',
        )

        # Delivery / Energy cells
        min_p = row.get("min_per_pass")
        tot_m = row.get("total_minutes")
        tps = row.get("decode_tps")
        wh_p = row.get("wh_per_pass")
        eur_p = row.get("eur_per_pass")

        parts.append(
            f'<text x="{col_minp}" y="{ry + 32}" font-family="{MONO}" font-size="12.5" font-weight="700" fill="{TEXT}" text-anchor="middle">'
            f"{f'{min_p:.2f}m' if min_p is not None else 'n/a'}</text>",
        )
        parts.append(
            f'<text x="{col_totm}" y="{ry + 32}" font-family="{MONO}" font-size="12" fill="{SUBTEXT}" text-anchor="middle">'
            f"{f'{tot_m:.1f}m' if tot_m is not None else 'n/a'}</text>",
        )
        parts.append(
            f'<text x="{col_tps}" y="{ry + 32}" font-family="{MONO}" font-size="12" fill="{TEAL if tps else MUTED}" text-anchor="middle">'
            f"{f'{tps:.1f}' if tps is not None else '—'}</text>",
        )
        parts.append(
            f'<text x="{col_whp}" y="{ry + 32}" font-family="{MONO}" font-size="12" fill="{PEACH if wh_p is not None else MUTED}" text-anchor="middle">'
            f"{f'{wh_p:.1f}' if wh_p is not None else 'n/a'}</text>",
        )
        parts.append(
            f'<text x="{col_eurp}" y="{ry + 32}" font-family="{MONO}" font-size="12" font-weight="700" fill="{GREEN if eur_p is not None else MUTED}" text-anchor="middle">'
            f"{f'€{eur_p:.4f}' if eur_p is not None else 'n/a'}</text>",
        )

    foot = data.get(
        "footnote",
        "Lower Min/Pass and Wh/Pass are better. Electricity priced at €0.18/kWh; TP4 rig hardware capex (€6,000) tracked separately as metadata.",
    )
    parts.append(
        f'<text x="36" y="{height - 22}" font-family="{FONT}" font-size="11" fill="{MUTED}">{_esc(foot)}</text>',
    )
    return _svg_wrap(width, height, parts)


def _place_bubble(
    cx: float,
    cy: float,
    r: float,
    bounds: tuple[int, int, int, int],
    placed: list[tuple[float, float, float]],
) -> tuple[float, float]:
    """Nudge a bubble gently if it overlaps an already-placed bubble inside bounds."""
    px0, px1, py0, py1 = bounds
    for _ in range(12):
        hit = False
        for bx, by, br in placed:
            if math.hypot(cx - bx, cy - by) < (r + br) * 0.72:
                cy = min(py1 - r - 2, max(py0 + r + 2, cy + (10 if cy <= by else -10)))
                cx = min(px1 - r - 2, max(px0 + r + 2, cx + 8))
                hit = True
                break
        if not hit:
            break
    placed.append((cx, cy, r))
    return cx, cy


def _render_frontier_panel(
    parts: list[str],
    ptitle: str,
    bounds: tuple[int, int, int, int],
    pmodels: list[dict[str, Any]],
    y_range: tuple[float, float],
    rank_of: dict[str, int],
) -> None:
    """Render one log-X panel of the split frontier."""
    px0, px1, py0, py1 = bounds
    pw, ph = px1 - px0, py1 - py0
    y_min, y_max = y_range
    parts.append(
        f'<rect x="{px0 - 20}" y="{py0 - 34}" width="{pw + 34}" height="{ph + 92}" rx="12" '
        f'fill="{MANTLE}" stroke="{BORDER}"/>',
    )
    parts.append(
        f'<text x="{px0}" y="{py0 - 12}" font-family="{FONT}" font-size="13" font-weight="700" fill="{TEXT}">{_esc(ptitle)}</text>',
    )

    xs = [float(m.get("min_per_pass") or 0.5) for m in pmodels if (m.get("min_per_pass") or 0) > 0]
    x_lo = min(xs) if xs else 0.5
    x_hi = max(xs) if xs else 10.0
    log_lo = math.log10(max(0.15, x_lo * 0.72))
    log_hi = math.log10(max(x_hi * 1.38, x_lo * 2.5))

    def map_x(v: float) -> float:
        return px0 + ((math.log10(max(0.1, v)) - log_lo) / max(0.1, log_hi - log_lo)) * pw

    def map_y(v: float) -> float:
        return py1 - ((max(y_min, min(y_max, v)) - y_min) / (y_max - y_min)) * ph

    step = 10 if (y_max - y_min) <= TIGHT_Y_SPAN else 20
    yv = math.ceil(y_min / step) * step
    while yv <= MAX_PCT:
        yy = map_y(yv)
        parts.append(f'<line x1="{px0}" y1="{yy:.1f}" x2="{px1}" y2="{yy:.1f}" stroke="{BORDER}" stroke-dasharray="3 3"/>')
        parts.append(
            f'<text x="{px0 - 8}" y="{yy + 4:.1f}" font-family="{MONO}" font-size="10.5" fill="{MUTED}" text-anchor="end">{yv:.0f}%</text>',
        )
        yv += step

    for tk in (0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0):
        if log_lo <= math.log10(tk) <= log_hi:
            xx = map_x(tk)
            parts.append(f'<line x1="{xx:.1f}" y1="{py0}" x2="{xx:.1f}" y2="{py1}" stroke="{BORDER}" stroke-dasharray="3 3"/>')
            lbl = f"{tk:.1f}m" if tk < 1 else f"{tk:.0f}m"
            parts.append(
                f'<text x="{xx:.1f}" y="{py1 + 20}" font-family="{MONO}" font-size="10.5" fill="{MUTED}" text-anchor="middle">{lbl}</text>',
            )

    parts.append(f'<line x1="{px0}" y1="{py1}" x2="{px1}" y2="{py1}" stroke="{AXIS}" stroke-width="1.4"/>')
    parts.append(f'<line x1="{px0}" y1="{py0}" x2="{px0}" y2="{py1}" stroke="{AXIS}" stroke-width="1.4"/>')
    parts.append(
        f'<text x="{px0 + pw / 2:.1f}" y="{py1 + 42}" font-family="{FONT}" font-size="11.5" fill="{SUBTEXT}" text-anchor="middle">'
        "Time to Success - min / pass (log scale, left is faster)</text>",
    )
    parts.append(
        f'<text x="{px1}" y="{py0 - 12}" font-family="{FONT}" font-size="10" font-weight="600" fill="{GREEN}" fill-opacity="0.9" text-anchor="end">'
        "Ideal: top-left</text>",
    )

    if not pmodels:
        parts.append(
            f'<text x="{px0 + pw / 2:.1f}" y="{py0 + ph / 2:.1f}" font-family="{FONT}" font-size="12.5" fill="{MUTED}" text-anchor="middle">'
            "OpenRouter hard-suite controls in flight</text>",
        )
        return
    max_s = max((float(m.get("size_val") or 1.0) for m in pmodels), default=1.0) or 1.0
    placed: list[tuple[float, float, float]] = []
    for m in pmodels:
        r = 12.0 + 12.0 * math.sqrt(max(0.0, float(m.get("size_val") or 0.0)) / max_s)
        cx, cy = _place_bubble(
            map_x(float(m.get("min_per_pass") or 0.5)),
            map_y(float(m.get("y_pct") or 0.0)),
            r,
            bounds,
            placed,
        )
        col = _kind_color(m.get("kind", ""))
        rk = rank_of[m["id"]]
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{col}" fill-opacity="0.26" '
            f'stroke="{col}" stroke-width="2.2"/>',
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy + 4.5:.1f}" font-family="{FONT}" font-size="11.5" '
            f'font-weight="700" fill="{TEXT}" text-anchor="middle">{rk}</text>',
        )


def render_split_frontier_svg(data: dict[str, Any]) -> str:
    """Render clean 2-panel Log-X Quality vs. Time-to-Success Frontier with numbered bubbles and zero leader-line clutter."""
    models: list[dict[str, Any]] = data.get("models", [])
    local_models = [m for m in models if m.get("kind") != "api"]
    api_models = [m for m in models if m.get("kind") == "api"]

    width = 1560
    height = 760
    parts: list[str] = []
    _header(
        parts,
        width,
        data.get("title", "Quality vs. Time to Success - Local Fleet vs. OpenRouter Controls"),
        data.get(
            "subtitle",
            "Log-X Time to Success (min / pass)  ·  Bubble size = Energy (Wh/pass) or API Cost ($/pass)  ·  Zero leader-line clutter",
        ),
        badge="2-PANEL LOG-X FRONTIER",
    )
    _legend_row(parts, 36, 94, {m.get("kind", "") for m in models})

    ranked = sorted(
        models,
        key=lambda m: (-float(m.get("y_pct", 0.0)), float(m.get("min_per_pass") or 9999.0)),
    )
    rank_of = {m["id"]: i + 1 for i, m in enumerate(ranked)}

    py0, py1 = 148, 668
    ph = py1 - py0
    all_y = [float(m.get("y_pct", 0.0)) for m in models] or [0.0, 100.0]
    y_min = max(0.0, math.floor((min(all_y) - 8.0) / 10.0) * 10.0)
    y_max = 102.0
    if y_max - y_min < MIN_Y_SPAN:
        y_min = max(0.0, y_max - 30.0)

    _render_frontier_panel(parts, "Local Fleet (Radiance TP4/TP2/TP1, Strata, Basalt)", (64, 564, py0, py1), local_models, (y_min, y_max), rank_of)
    _render_frontier_panel(parts, "OpenRouter API Controls (Exact Matched Models)", (612, 1112, py0, py1), api_models, (y_min, y_max), rank_of)

    kx0 = 1152
    kw = width - kx0 - 28
    parts.append(
        f'<rect x="{kx0}" y="{py0 - 34}" width="{kw}" height="{ph + 92}" rx="12" fill="{MANTLE}" stroke="{BORDER}"/>',
    )
    parts.append(
        f'<text x="{kx0 + 16}" y="{py0 - 12}" font-family="{FONT}" font-size="13" font-weight="700" fill="{TEXT}">Ranked Key (Quality -> Speed)</text>',
    )
    row_step = min(30, max(20, int((ph + 34) / max(1, len(ranked)))))
    for i, m in enumerate(ranked):
        ky = py0 + 14 + i * row_step
        if ky > py1 + 42:
            break
        col = _kind_color(m.get("kind", ""))
        rk = rank_of[m["id"]]
        parts.append(f'<circle cx="{kx0 + 22}" cy="{ky - 4}" r="9" fill="{col}" fill-opacity="0.28" stroke="{col}" stroke-width="1.5"/>')
        parts.append(
            f'<text x="{kx0 + 22}" y="{ky}" font-family="{FONT}" font-size="10" font-weight="700" fill="{TEXT}" text-anchor="middle">{rk}</text>',
        )
        parts.append(
            f'<text x="{kx0 + 38}" y="{ky}" font-family="{FONT}" font-size="11" font-weight="600" fill="{TEXT}">'
            f"{_esc(_clip(m['short_label'], 22))}</text>",
        )
        meta_s = f"{m['y_pct']:.0f}% · {m['min_per_pass']:.2f}m · {m['cost_tag']}"
        parts.append(
            f'<text x="{kx0 + kw - 14}" y="{ky}" font-family="{MONO}" font-size="9.8" fill="{SUBTEXT}" text-anchor="end">{_esc(meta_s)}</text>',
        )

    foot = data.get(
        "footnote",
        "Bubble number maps to the ranked key on the right. No leader-line clutter or per-dimension sub-dots. Electricity €0.18/kWh; TP4 capex €6,000.",
    )
    parts.append(
        f'<text x="36" y="{height - 20}" font-family="{FONT}" font-size="11" fill="{MUTED}">{_esc(foot)}</text>',
    )
    return _svg_wrap(width, height, parts)


def render_tosuccess_leaderboard_svg(data: dict[str, Any]) -> str:
    """Render upgraded To-Success Fleet Leaderboard (Pass@1, Pass@N, Iters, Min/pass, Total min, $/pass or €/pass, Wh/pass, Reqs)."""
    rows: list[dict[str, Any]] = data.get("models", [])
    width = 1540
    row_h = 44
    top_y = 144
    height = top_y + max(1, len(rows)) * row_h + 74

    parts: list[str] = []
    _header(
        parts,
        width,
        data.get("title", "Fleet To-Success Leaderboard"),
        data.get(
            "subtitle",
            "Weighted on Time to Success, Cost to Success ($ / Wh @ €0.18/kWh), and Iterations to Success  ·  TP4 rig capex €6,000",
        ),
        badge="TO-SUCCESS LEADERBOARD",
    )
    _legend_row(parts, 36, 92, {r.get("kind", "") for r in rows})

    card_h = max(1, len(rows)) * row_h + 44
    parts.append(
        f'<rect x="28" y="{top_y - 44}" width="{width - 56}" height="{card_h}" rx="12" fill="{MANTLE}" stroke="{BORDER}"/>',
    )

    # Bar zone + columns
    bar_x0, bar_w = 395, 290
    cols = [
        ("SCORE", 735),
        ("PASS@1", 815),
        ("PASS@N", 895),
        ("AVG\nITERS", 972),
        ("MIN /\nPASS", 1052),
        ("TOTAL\nMIN", 1132),
        ("COST /\nPASS", 1222),
        ("Wh /\nPASS", 1316),
        ("AVG\nREQS", 1404),
        ("TOK/S", 1474),
    ]
    parts.append(
        f'<text x="48" y="{top_y - 16}" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{MUTED}">MODEL / HOST</text>',
    )
    parts.append(
        f'<text x="{bar_x0 + bar_w / 2:.1f}" y="{top_y - 16}" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{MUTED}" text-anchor="middle">QUALITY DISTRIBUTION (0-100%)</text>',
    )
    for clbl, cx in cols:
        if "\n" in clbl:
            l1, l2 = clbl.split("\n")
            parts.append(f'<text x="{cx}" y="{top_y - 24}" font-family="{FONT}" font-size="10.5" font-weight="700" fill="{SUBTEXT}" text-anchor="middle">{_esc(l1)}</text>')
            parts.append(f'<text x="{cx}" y="{top_y - 10}" font-family="{FONT}" font-size="10" fill="{MUTED}" text-anchor="middle">{_esc(l2)}</text>')
        else:
            parts.append(f'<text x="{cx}" y="{top_y - 16}" font-family="{FONT}" font-size="10.5" font-weight="700" fill="{SUBTEXT}" text-anchor="middle">{_esc(clbl)}</text>')

    parts.append(f'<line x1="36" y1="{top_y}" x2="{width - 36}" y2="{top_y}" stroke="{BORDER}" stroke-width="1.2"/>')

    # Vertical guide ticks inside bar zone
    for tk in (0, 25, 50, 75, 100):
        tx = bar_x0 + (tk / 100.0) * bar_w
        parts.append(
            f'<line x1="{tx:.1f}" y1="{top_y}" x2="{tx:.1f}" y2="{top_y + len(rows) * row_h}" stroke="{BORDER}" stroke-dasharray="2 3"/>',
        )

    for idx, row in enumerate(rows):
        ry = top_y + idx * row_h
        if idx % 2 == 1:
            parts.append(f'<rect x="30" y="{ry}" width="{width - 60}" height="{row_h}" fill="{SURFACE}" fill-opacity="0.35"/>')
        col = _kind_color(row.get("kind", ""))
        parts.append(f'<rect x="36" y="{ry + 8}" width="4" height="{row_h - 16}" rx="2" fill="{col}"/>')
        parts.append(
            f'<text x="48" y="{ry + 19}" font-family="{FONT}" font-size="12.5" font-weight="700" fill="{TEXT}">{_esc(_clip(row["label"], 36))}</text>',
        )
        parts.append(
            f'<text x="48" y="{ry + 35}" font-family="{FONT}" font-size="10" fill="{MUTED}">{_esc(_clip(row.get("sublabel", ""), 46))}</text>',
        )

        # Clean horizontal quality bar + min..max range whisker
        score = max(0.0, min(100.0, float(row.get("score_pct", 0.0))))
        parts.append(f'<rect x="{bar_x0}" y="{ry + 14}" width="{bar_w}" height="16" rx="8" fill="{SURFACE2}"/>')
        bw = (score / 100.0) * bar_w
        parts.append(f'<rect x="{bar_x0}" y="{ry + 14}" width="{bw:.1f}" height="16" rx="8" fill="{col}" fill-opacity="0.78"/>')
        parts.append(f'<circle cx="{bar_x0 + bw:.1f}" cy="{ry + 22}" r="4.5" fill="{BG}" stroke="{TEXT}" stroke-width="1.8"/>')

        p1 = row.get("pass_at_1_str", "—")
        pn = row.get("pass_at_n_str", "—")
        iters = row.get("avg_iters")
        min_p = row.get("min_per_pass")
        tot_m = row.get("total_minutes")
        cost_p = row.get("cost_per_pass_str", "—")
        wh_p = row.get("wh_per_pass")
        reqs = row.get("avg_reqs")
        tps = row.get("eff_tok_s")

        vals = [
            (f"{score:.1f}%", 735, TEXT, True),
            (p1, 815, TEAL, False),
            (pn, 895, GREEN, True),
            (f"{iters:.2f}" if iters is not None else "1.00", 972, SUBTEXT, False),
            (f"{min_p:.2f}m" if min_p is not None else "n/a", 1052, TEXT, True),
            (f"{tot_m:.1f}m" if tot_m is not None else "n/a", 1132, SUBTEXT, False),
            (cost_p, 1222, GREEN if cost_p.startswith("€") else BLUE, True),
            (f"{wh_p:.1f}" if wh_p is not None else "n/a", 1316, PEACH if wh_p is not None else MUTED, False),
            (f"{reqs:.1f}" if reqs is not None else "—", 1404, SUBTEXT, False),
            (f"{tps:.0f}" if tps is not None else "—", 1474, TEAL if tps else MUTED, False),
        ]
        for txt, cx, fg, bold in vals:
            fw = ' font-weight="700"' if bold else ""
            parts.append(
                f'<text x="{cx}" y="{ry + 26}" font-family="{MONO}" font-size="11.5"{fw} fill="{fg}" text-anchor="middle">{_esc(txt)}</text>',
            )

    foot = data.get(
        "footnote",
        "Cost/Pass shows € electricity (@ €0.18/kWh) for metered local GPUs and USD API spend for OpenRouter controls. TP4 rig capex (€6,000) recorded separately.",
    )
    parts.append(
        f'<text x="36" y="{height - 20}" font-family="{FONT}" font-size="11" fill="{MUTED}">{_esc(foot)}</text>',
    )
    return _svg_wrap(width, height, parts)


def render_categories_2x2_svg(data: dict[str, Any]) -> str:
    """Render clean 2x2 capability, cost-per-pass, regular-vs-uncensored, and local-vs-API speedup dashboard."""
    width = 1520
    height = 880
    parts: list[str] = []
    _header(
        parts,
        width,
        data.get("title", "Fleet Diagnostics — Roles, Cost per Pass, Uncensored Delta & Local vs. API Speed"),
        data.get(
            "subtitle",
            "Clean 2x2 breakdown  ·  Electricity €0.18/kWh  ·  TP4 rig capex €6,000  ·  Zero overlapping dots",
        ),
        badge="2x2 FLEET DIAGNOSTICS",
    )

    cards = [
        (28, 100, 720, 355),
        (772, 100, 720, 355),
        (28, 478, 720, 355),
        (772, 478, 720, 355),
    ]
    for x, y, w, h in cards:
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{MANTLE}" stroke="{BORDER}"/>')

    # Panel 1 (TL): Role-Chain Pass % by Model (horizontal sorted bars)
    p1 = data.get("role_bars", [])
    x0, y0, pw, _ = cards[0]
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 28}" font-family="{FONT}" font-size="14" font-weight="700" fill="{TEXT}">1. Role-Chain Pass Rate (10 Real-Repo Tasks)</text>')
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 46}" font-family="{FONT}" font-size="11" fill="{MUTED}">Architect + Reviewer + Review-Defender + Documenter</text>')
    bx0, bw = x0 + 250, 360
    for i, item in enumerate(p1[:7]):
        by = y0 + 68 + i * 38
        col = _kind_color(item.get("kind", ""))
        pct = float(item.get("pct", 0.0))
        parts.append(f'<text x="{x0 + 240}" y="{by + 16}" font-family="{FONT}" font-size="11.5" font-weight="600" fill="{TEXT}" text-anchor="end">{_esc(_clip(item["label"], 28))}</text>')
        parts.append(f'<rect x="{bx0}" y="{by + 3}" width="{bw}" height="18" rx="9" fill="{SURFACE2}"/>')
        parts.append(f'<rect x="{bx0}" y="{by + 3}" width="{bw * pct / 100.0:.1f}" height="18" rx="9" fill="{col}" fill-opacity="0.82"/>')
        parts.append(f'<text x="{bx0 + bw + 10}" y="{by + 16}" font-family="{MONO}" font-size="11" font-weight="700" fill="{TEXT}">{pct:.0f}% ({item["min_p"]:.1f}m)</text>')

    # Panel 2 (TR): Energy & API Cost per Pass (log bar chart)
    p2 = data.get("cost_bars", [])
    x0, y0, pw, _ = cards[1]
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 28}" font-family="{FONT}" font-size="14" font-weight="700" fill="{TEXT}">2. Marginal Cost per Pass (Local € @ €0.18/kWh vs. API $)</text>')
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 46}" font-family="{FONT}" font-size="11" fill="{MUTED}">Shorter is cheaper  ·  Local metered via VictoriaMetrics Wh</text>')
    bx0, bw = x0 + 250, 340
    max_c = max((float(it.get("cost_eur_equiv", 0.001)) for it in p2), default=0.05) or 0.05
    for i, item in enumerate(p2[:7]):
        by = y0 + 68 + i * 38
        col = _kind_color(item.get("kind", ""))
        val = float(item.get("cost_eur_equiv", 0.0))
        frac = min(1.0, math.sqrt(max(0.0, val) / max_c))
        parts.append(f'<text x="{x0 + 240}" y="{by + 16}" font-family="{FONT}" font-size="11.5" font-weight="600" fill="{TEXT}" text-anchor="end">{_esc(_clip(item["label"], 28))}</text>')
        parts.append(f'<rect x="{bx0}" y="{by + 3}" width="{bw}" height="18" rx="9" fill="{SURFACE2}"/>')
        parts.append(f'<rect x="{bx0}" y="{by + 3}" width="{max(6.0, bw * frac):.1f}" height="18" rx="9" fill="{col}" fill-opacity="0.82"/>')
        parts.append(f'<text x="{bx0 + bw + 10}" y="{by + 16}" font-family="{MONO}" font-size="11" font-weight="700" fill="{TEXT}">{_esc(item["tag"])}</text>')

    # Panel 3 (BL): Regular vs. Uncensored & Quantization Head-to-Head
    p3 = data.get("paired_deltas", [])
    x0, y0, pw, _ = cards[2]
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 28}" font-family="{FONT}" font-size="14" font-weight="700" fill="{TEXT}">3. Regular vs. Uncensored &amp; Host Quantization Deltas</text>')
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 46}" font-family="{FONT}" font-size="11" fill="{MUTED}">Direct apples-to-apples comparisons on identical 10-task Role-Chain</text>')
    for i, pair in enumerate(p3[:4]):
        py = y0 + 70 + i * 66
        parts.append(f'<rect x="{x0 + 20}" y="{py}" width="{pw - 40}" height="54" rx="8" fill="{SURFACE}" stroke="{BORDER}"/>')
        parts.append(f'<text x="{x0 + 34}" y="{py + 21}" font-family="{FONT}" font-size="12" font-weight="700" fill="{TEXT}">{_esc(pair["pair_title"])}</text>')
        parts.append(f'<text x="{x0 + 34}" y="{py + 40}" font-family="{MONO}" font-size="11" fill="{SUBTEXT}">{_esc(pair["detail"])}</text>')
        d_col = GREEN if pair.get("delta_good", True) else ROSE
        parts.append(f'<text x="{x0 + pw - 34}" y="{py + 32}" font-family="{MONO}" font-size="13" font-weight="700" fill="{d_col}" text-anchor="end">{_esc(pair["delta_badge"])}</text>')

    # Panel 4 (BR): Local Radiance vs. Matched OpenRouter Delivery Time (v2 Hard Suite)
    p4 = data.get("speedup_pairs", [])
    x0, y0, pw, _ = cards[3]
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 28}" font-family="{FONT}" font-size="14" font-weight="700" fill="{TEXT}">4. Local Fleet vs. Matched OpenRouter Speed (v2 Hard Suite)</text>')
    parts.append(f'<text x="{x0 + 20}" y="{y0 + 46}" font-family="{FONT}" font-size="11" fill="{MUTED}">Total minutes to 30/30 across OCaml5, Lean4, Rust, Kotlin, JMH (shorter is faster)</text>')
    bx0, bw = x0 + 215, 360
    max_m = max((max(float(it["local_m"]), float(it["api_m"])) for it in p4), default=60.0) or 60.0
    for i, item in enumerate(p4[:5]):
        by = y0 + 68 + i * 52
        parts.append(f'<text x="{x0 + 205}" y="{by + 22}" font-family="{FONT}" font-size="11.5" font-weight="700" fill="{TEXT}" text-anchor="end">{_esc(item["label"])}</text>')
        lw = max(6.0, bw * float(item["local_m"]) / max_m)
        aw = max(6.0, bw * float(item["api_m"]) / max_m)
        parts.append(f'<rect x="{bx0}" y="{by + 4}" width="{lw:.1f}" height="14" rx="7" fill="{TEAL}"/>')
        parts.append(f'<text x="{bx0 + lw + 8:.1f}" y="{by + 15}" font-family="{MONO}" font-size="10.5" fill="{TEAL}">Local {item["local_m"]:.1f}m</text>')
        parts.append(f'<rect x="{bx0}" y="{by + 23}" width="{aw:.1f}" height="14" rx="7" fill="{BLUE}"/>')
        parts.append(f'<text x="{bx0 + aw + 8:.1f}" y="{by + 34}" font-family="{MONO}" font-size="10.5" fill="{BLUE}">OR {item["api_m"]:.1f}m</text>')

    parts.append(
        f'<text x="36" y="{height - 16}" font-family="{FONT}" font-size="11" fill="{MUTED}">'
        "Note: muse-glimmer-1.5 runs reflect stock Radiance 2.11.0 upstream issues StillDeadcode/radiance#1433 &amp; #1473.  ·  TP4 rig capex €6,000 tracked separately.</text>",
    )
    return _svg_wrap(width, height, parts)


def render_png(rsvg: str, svg: Path, png: Path) -> None:
    subprocess.run(
        [rsvg, f"--zoom={PNG_ZOOM}", "-o", str(png), str(svg)],
        check=True,
        timeout=PNG_TIMEOUT_SECONDS,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="path to fleet-graphics-bundle.json")
    parser.add_argument("out_dir", type=Path, help="output directory for SVGs and PNGs")
    parser.add_argument("--svg-only", action="store_true")
    parser.add_argument("--rsvg-bin", default=None)
    args = parser.parse_args(argv)

    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)

    outputs: list[tuple[str, str]] = []
    if "roles" in bundle:
        outputs.append(("roles", render_roles_svg(bundle["roles"])))
    if "frontier" in bundle:
        outputs.append(("frontier", render_split_frontier_svg(bundle["frontier"])))
    if "leaderboard" in bundle:
        outputs.append(("leaderboard", render_tosuccess_leaderboard_svg(bundle["leaderboard"])))
    if "categories" in bundle:
        outputs.append(("categories", render_categories_2x2_svg(bundle["categories"])))

    rsvg = None if args.svg_only else shutil.which(args.rsvg_bin or "rsvg-convert")
    for stem, svg_text in outputs:
        svg_path = args.out_dir / f"{stem}.svg"
        svg_path.write_text(svg_text, encoding="utf-8")
        if rsvg:
            png_path = args.out_dir / f"{stem}.png"
            render_png(rsvg, svg_path, png_path)
            print(f"rendered {png_path}")
        else:
            print(f"wrote {svg_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
