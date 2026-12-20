"""Render Image-1 leaderboard and Image-2 frontier charts from fleet JSON."""

import argparse
import html
import json
import math
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NotRequired, TypedDict, cast

FONT = "DejaVu Sans, sans-serif"
MILLION = 1_000_000
THOUSAND = 1_000
GRID_SINGLE_STEP_MAX = 60.0
MIN_FRONTIER_POINTS = 2
EXIT_USAGE = 2
PNG_ZOOM = "2"
PNG_TIMEOUT_SECONDS = 120
LEGEND_X0 = 44
LEGEND_X1 = 174
LEGEND_Y = 108
CATEGORY_LEGEND_STEP = 128

# Tokyo Night / Catppuccin Mocha surfaces on a dark canvas.
CANVAS_BG = "#1E1E2E"
MANTLE_BG = "#181825"
SURFACE_BG = "#24273A"
HIGHLIGHT_BG = "#1F2B46"
BORDER_COLOR = "#313244"
AXIS_COLOR = "#585B70"
TEXT_COLOR = "#CDD6F4"
SUBTEXT_COLOR = "#A6ADC8"
MUTED_COLOR = "#7F849C"

# Sidebar rows shrink as the fleet grows so 17 models stay on one readable canvas.
FULL_SIDEBAR_STEP = 74
COMPACT_SIDEBAR_STEP = 56
DENSE_SIDEBAR_STEP = 42
COMPACT_MODEL_LIMIT = 6
DENSE_MODEL_LIMIT = 10
SIDEBAR_TOP_FULL = 78
SIDEBAR_TOP_COMPACT = 70
SIDEBAR_TOP_DENSE = 60
SIDEBAR_CLIP_CHARS = 46
BUBBLE_NAME_CLIP_CHARS = 30
MODEL_ABBR: dict[str, str] = {"Qwen4-35B-A3B": "Qwen4-35B"}
HOST_ABBR: dict[str, str] = {
    "OpenRouter": "OR",
    "Strata Q4_K_M": "Strata",
    "Basalt NVFP4": "Basalt",
    "Radiance TP1": "TP1",
    "Radiance TP2": "TP2",
    "Radiance TP4": "TP4",
}

# A large fleet can hold one stalled run that dwarfs every healthy delivery time.
OUTLIER_MIN_MODELS = 5
OUTLIER_RATIO = 2.5
DEFAULT_X_HEADROOM = 1.18
HEALTHY_X_HEADROOM = 1.15
OUTLIER_BANNER_FONT = 11.0
OUTLIER_BANNER_LINE_H = 16

# Approximate DejaVu Sans advance widths, used only for label collision tests.
BOLD_CHAR_WIDTH = 0.60
REGULAR_CHAR_WIDTH = 0.55
LABEL_LINE_GAP = 14
LABEL_PAD = 3
BUBBLE_BOX_PAD = 4
DIRECT_BELOW_GAP = 16
GRID_ROW_STEP = 36

KIND_COLORS: dict[str, tuple[str, str]] = {
    "local-radiance-tp4": ("#94E2D5", "#A6E3A1"),
    "local-radiance-split": ("#CBA6F7", "#F5C2E7"),
    "api": ("#7AA2F7", "#B4BEFE"),
    "local-basalt": ("#FAB387", "#F9E2AF"),
    "local-strata": ("#F38BA8", "#F5C2E7"),
    # Legacy summaries keep the original teal TP4 pair.
    "local-radiance": ("#94E2D5", "#A6E3A1"),
}

CATEGORY_LEGEND: tuple[tuple[str, str, str], ...] = (
    ("API control", "#7AA2F7", "api"),
    ("Basalt", "#FAB387", "local-basalt"),
    ("Strata", "#F38BA8", "local-strata"),
    ("Radiance TP4", "#94E2D5", "local-radiance-tp4"),
    ("Radiance TP1/TP2", "#CBA6F7", "local-radiance-split"),
)

LEADERBOARD_COLS: tuple[tuple[str, int], ...] = (
    ("judge\nscore", 748),
    ("pass\n(4/4)", 816),
    ("cap /\nerr", 882),
    ("tokens /\ntask*", 954),
    ("min /\ntask", 1024),
    ("total\nmin", 1090),
    ("tok/s", 1152),
    ("Wh\n(VM)", 1218),
)

AGENTIC_LEADERBOARD_COLS: tuple[tuple[str, int], ...] = (
    ("judge\nscore", 748),
    ("auto\nscore", 812),
    ("not\ncomp", 872),
    ("no\npatch", 930),
    ("reqs", 988),
    ("cost $", 1044),
    ("pass\n(4/4)", 1100),
    ("cap /\nerr", 1156),
    ("tokens /\ntask*", 1222),
    ("min /\ntask", 1288),
    ("total\nmin", 1348),
    ("tok/s", 1404),
    ("Wh\n(VM)", 1462),
)

LEADERBOARD_AGENTIC_WIDTH = 1520

SCORE_TICKS: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0)

MODEL_PALETTE: tuple[str, ...] = (
    "#7AA2F7",  # Tokyo Night blue
    "#94E2D5",  # Mocha teal
    "#A6E3A1",  # Mocha green
    "#CBA6F7",  # Mocha mauve
    "#FAB387",  # Mocha peach
    "#F38BA8",  # Mocha red
    "#F9E2AF",  # Mocha yellow
    "#74C7EC",  # Mocha sky
    "#F5C2E7",  # Mocha pink
    "#B4BEFE",  # Tokyo Night lavender
    "#89DCEB",  # Mocha sapphire
    "#EBA0AC",  # Mocha flamingo
    "#BB9AF7",  # Tokyo Night purple
    "#7DCFFF",  # Tokyo Night cyan
)


class DimensionStats(TypedDict):
    """Score and delivery subtotal for one capability dimension."""

    score_pct: float
    pass_count: int
    graded_count: int
    minutes: float
    output_tokens: int


class ModelRecord(TypedDict):
    """One model row in the baseline summary."""

    id: str
    label: str
    sublabel: str
    kind: str
    effort: NotRequired[str]
    concurrency: NotRequired[int]
    batch_minutes: NotRequired[float]
    avg_iters: NotRequired[float]
    score_pct: float
    mean_checks: float
    pass_count: int
    pass_pct: float
    graded_count: int
    total_tasks: int
    cap_or_err_count: int
    total_minutes: float
    min_per_task: float
    median_task_s: float
    total_output_tokens: int
    avg_output_tokens: float
    total_reasoning_tokens: int
    reasoning_pct: float
    eff_tok_s: float
    avg_ttft_ms: float
    total_turns: int
    wh: float | None
    task_scores_01: list[float]
    dimensions: dict[str, DimensionStats]
    tasks: dict[str, object]
    highlight: NotRequired[bool]
    auto_score_pct: NotRequired[float | None]
    not_compiling: NotRequired[int]
    no_patch: NotRequired[int]
    avg_turns: NotRequired[float]
    cost_usd: NotRequired[float | None]
    tool_errors: NotRequired[int]


class BaselineSummary(TypedDict):
    """Top-level payload shared by both chart styles."""

    title: str
    subtitle: str
    footnote: str
    models: list[ModelRecord]


def avg_requests(model: ModelRecord) -> float:
    """Return the inner request count, accepting the legacy avg_turns key."""
    value = model.get("avg_turns")
    if value is None:
        value = model.get("avg_requests", 0.0)
    return float(value)


def clip_text(text: str, limit: int = SIDEBAR_CLIP_CHARS) -> str:
    """Shorten one compact sidebar line so it fits inside the card."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def compact_bubble_name(label: str) -> str:
    """Shorten one model label to a unique, compact bubble name."""
    if " · " not in label:
        return clip_text(label, BUBBLE_NAME_CLIP_CHARS)
    model, host = label.split(" · ", 1)
    short_model = MODEL_ABBR.get(model, model)
    short_host = HOST_ABBR.get(host, host)
    return clip_text(f"{short_model} · {short_host}", BUBBLE_NAME_CLIP_CHARS)


def fmt_tokens(val: float) -> str:
    """Format a token count for a compact table cell."""
    if val >= MILLION:
        return f"{val / MILLION:.2f}M"
    if val >= THOUSAND:
        return f"{val / THOUSAND:.1f}k"
    return str(round(val))


def kde_curve(
    values: list[float],
    x_min: float,
    x_max: float,
    steps: int = 80,
    bw: float = 0.14,
) -> list[tuple[float, float]]:
    """Return a normalized Gaussian density curve over the score range."""
    if not values:
        return []
    xs = [x_min + (x_max - x_min) * i / (steps - 1) for i in range(steps)]
    ys: list[float] = []
    for x in xs:
        density = sum(math.exp(-0.5 * ((x - value) / bw) ** 2) for value in values)
        ys.append(density / (len(values) * bw * math.sqrt(2 * math.pi)))
    peak = max(ys) or 1.0
    return [(x, y / peak) for x, y in zip(xs, ys, strict=True)]


def percentile(sorted_vals: list[float], p: float) -> float:
    """Interpolate the p-quantile of an already sorted sample."""
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * p
    lo = math.floor(k)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = k - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def distinct_efforts(models: list[ModelRecord]) -> list[str]:
    """Return the sorted non-empty effort tiers present in a fleet."""
    return sorted({effort for model in models if (effort := model.get("effort"))})


def effort_slug(effort: str) -> str:
    """Return a filename-safe slug for one effort tier."""
    return re.sub(r"[^a-z0-9]+", "-", effort.strip().lower()).strip("-") or "default"


def distinct_concurrencies(models: list[ModelRecord]) -> list[int]:
    """Return the sorted concurrency levels present in a fleet."""
    return sorted(
        {value for model in models if (value := model.get("concurrency")) is not None},
    )


def concurrency_slug(value: int) -> str:
    """Return a filename-safe slug for one concurrency level."""
    return f"c{value}"


def concurrency_note(models: list[ModelRecord]) -> str:
    """Return a short subtitle suffix for batch concurrency and iteration counts."""
    parts: list[str] = []
    levels = distinct_concurrencies(models)
    if levels:
        parts.append("Concurrency: " + ", ".join(f"c={value}" for value in levels))
    iters = sorted(
        {value for model in models if (value := model.get("avg_iters")) is not None},
    )
    if iters:
        parts.append("Avg iters: " + ", ".join(f"{value:.1f}" for value in iters))
    return "  ·  ".join(parts)


def _score_x(score01: float, x0: float, plot_w: float) -> float:
    """Map a zero-to-one score to a leaderboard plot coordinate."""
    return x0 + max(0.0, min(1.0, score01)) * plot_w


def _leaderboard_legend(models: list[ModelRecord]) -> list[str]:
    """Build the score-spread key and the category dots for the leaderboard header."""
    lx0, lx1, ly = LEGEND_X0, LEGEND_X1, LEGEND_Y
    parts = [
        (
            f'<path d="M {lx0} {ly} C {lx0 + 30} {ly - 1}, {lx0 + 46} {ly - 14}, {(lx0 + lx1) / 2} {ly - 14} '
            f"C {lx1 - 46} {ly - 14}, {lx1 - 30} {ly - 1}, {lx1} {ly} "
            f"C {lx1 - 30} {ly + 1}, {lx1 - 46} {ly + 14}, {(lx0 + lx1) / 2} {ly + 14} "
            f'C {lx0 + 46} {ly + 14}, {lx0 + 30} {ly + 1}, {lx0} {ly} Z" fill="{MUTED_COLOR}"/>'
        ),
        f'<line x1="{lx0 + 42}" y1="{ly}" x2="{lx1 - 42}" y2="{ly}" stroke="{SUBTEXT_COLOR}" stroke-width="3.2" stroke-linecap="round"/>',
        f'<circle cx="{(lx0 + lx1) / 2}" cy="{ly}" r="5" fill="{CANVAS_BG}" stroke="{TEXT_COLOR}" stroke-width="2.2"/>',
        f'<text x="190" y="{ly - 3}" font-size="12" fill="{SUBTEXT_COLOR}">per-task score spread · median (dot) · IQR (bar)</text>',
        f'<text x="190" y="{ly + 15}" font-size="12" fill="{SUBTEXT_COLOR}">further right = higher score · narrower = more consistent</text>',
    ]
    present_kinds = {model["kind"] for model in models}
    if "local-radiance" in present_kinds:
        # A legacy summary maps onto the TP4 badge instead of losing its key.
        present_kinds.add("local-radiance-tp4")
    lx = 560
    for label, color, kind_key in CATEGORY_LEGEND:
        if kind_key not in present_kinds:
            continue
        parts.append(f'<circle cx="{lx}" cy="{ly - 2}" r="6" fill="{color}"/>')
        parts.append(
            f'<text x="{lx + 12}" y="{ly + 3}" font-size="13" font-weight="600" fill="{TEXT_COLOR}">{label}</text>',
        )
        lx += CATEGORY_LEGEND_STEP
    return parts


def _column_headers(cols: tuple[tuple[str, int], ...]) -> list[str]:
    """Build the two-line header above the leaderboard metric columns."""
    parts: list[str] = []
    for title, cx in cols:
        for idx, line in enumerate(title.split("\n")):
            parts.append(
                f'<text x="{cx}" y="{134 + idx * 15}" font-size="11.5" font-weight="600" '
                f'fill="{SUBTEXT_COLOR}" text-anchor="middle">{html.escape(line)}</text>',
            )
    return parts


def _score_gridlines(x0: float, plot_w: float, top_y: float, bot_y: float) -> list[str]:
    """Build the vertical score gridlines and their percentage labels."""
    parts: list[str] = []
    for tick in SCORE_TICKS:
        tx = _score_x(tick, x0, plot_w)
        parts.append(
            f'<line x1="{tx:.1f}" y1="{top_y}" x2="{tx:.1f}" y2="{bot_y}" stroke="{BORDER_COLOR}" stroke-width="1"/>',
        )
        parts.append(
            f'<text x="{tx:.1f}" y="{bot_y + 18}" font-size="11.5" fill="{MUTED_COLOR}" text-anchor="middle">{int(tick * 100)}%</text>',
        )
    return parts


def _agentic_data_present(data: BaselineSummary) -> bool:
    """Return whether any model carries the new agentic telemetry fields."""
    return any("auto_score_pct" in model for model in data["models"])


def _score_cell(value: float) -> str:
    """Format one zero-to-one score in the leaderboard's compact style."""
    return f"{max(0.0, min(100.0, value)) / 100:.2f}"


def _metric_cells(model: ModelRecord, cy: float, agentic: bool) -> list[str]:
    """Build the aligned metric values for one leaderboard row."""
    wh_str = f"{model['wh']:.1f}" if model.get("wh") is not None else "n/a"
    if agentic:
        auto = model.get("auto_score_pct")
        auto_str = _score_cell(auto) if auto is not None else "n/a"
        cost = model.get("cost_usd")
        cost_str = f"{cost:.2f}" if cost is not None else "n/a"
        vals: tuple[tuple[str, bool], ...] = (
            (f"{model['score_pct'] / 100:.2f}", True),
            (auto_str, True),
            (str(model.get("not_compiling", 0)), False),
            (str(model.get("no_patch", 0)), False),
            (f"{avg_requests(model):.1f}", False),
            (cost_str, False),
            (f"{model['pass_count']}/{model['graded_count']}", False),
            (f"{model['cap_or_err_count']}/{model['total_tasks']}", False),
            (fmt_tokens(model["avg_output_tokens"]), False),
            (f"{model['min_per_task']:.2f}", False),
            (f"{model['total_minutes']:.1f}", True),
            (f"{model['eff_tok_s']:.0f}", False),
            (wh_str, False),
        )
        cols = AGENTIC_LEADERBOARD_COLS
    else:
        vals = (
            (f"{model['score_pct'] / 100:.2f}", True),
            (f"{model['pass_count']}/{model['graded_count']}", False),
            (f"{model['cap_or_err_count']}/{model['total_tasks']}", False),
            (fmt_tokens(model["avg_output_tokens"]), False),
            (f"{model['min_per_task']:.2f}", False),
            (f"{model['total_minutes']:.1f}", True),
            (f"{model['eff_tok_s']:.0f}", False),
            (wh_str, False),
        )
        cols = LEADERBOARD_COLS
    parts: list[str] = []
    for (txt, bold), (_, cx) in zip(vals, cols, strict=True):
        weight = "700" if bold else "500"
        parts.append(
            f'<text x="{cx}" y="{cy + 5}" font-size="14" font-weight="{weight}" '
            f'text-anchor="middle">{html.escape(txt)}</text>',
        )
    return parts


def _leaderboard_row(
    model: ModelRecord,
    idx: int,
    width: int,
    row_h: int,
    header_h: int,
    x0: float,
    plot_w: float,
    agentic: bool,
) -> list[str]:
    """Build one leaderboard row with its spread, IQR, median, and metrics."""
    ry = header_h + idx * row_h
    cy = ry + row_h / 2
    parts: list[str] = []
    if model.get("highlight") or model["kind"] == "api":
        parts.append(
            f'<rect x="24" y="{ry + 4}" width="{width - 48}" height="{row_h - 8}" rx="6" fill="{HIGHLIGHT_BG}"/>',
        )
    elif idx % 2 == 1:
        parts.append(
            f'<rect x="24" y="{ry + 4}" width="{width - 48}" height="{row_h - 8}" rx="6" fill="{SURFACE_BG}"/>',
        )

    fill_col, stroke_col = KIND_COLORS.get(model["kind"], (MUTED_COLOR, SUBTEXT_COLOR))
    parts.append(
        f'<text x="315" y="{cy + 4}" font-size="14.5" font-weight="700" '
        f'text-anchor="end">{html.escape(model["label"])}</text>',
    )
    if model.get("sublabel"):
        parts.append(
            f'<text x="315" y="{cy + 20}" font-size="11" fill="{SUBTEXT_COLOR}" '
            f'text-anchor="end">{html.escape(model["sublabel"])}</text>',
        )

    scores01 = sorted(model["task_scores_01"])
    curve = kde_curve(scores01, 0.0, 1.0, steps=72, bw=0.13)
    if curve:
        amp = 21.0
        top_pts = [
            f"{_score_x(x, x0, plot_w):.1f},{cy - y * amp:.1f}" for x, y in curve
        ]
        bot_pts = [
            f"{_score_x(x, x0, plot_w):.1f},{cy + y * amp:.1f}"
            for x, y in reversed(curve)
        ]
        parts.append(
            f'<polygon points="{" ".join(top_pts + bot_pts)}" fill="{fill_col}" fill-opacity="0.62"/>',
        )
    q25 = percentile(scores01, 0.25)
    q50 = percentile(scores01, 0.50)
    q75 = percentile(scores01, 0.75)
    parts.append(
        f'<line x1="{_score_x(q25, x0, plot_w):.1f}" y1="{cy:.1f}" '
        f'x2="{_score_x(q75, x0, plot_w):.1f}" y2="{cy:.1f}" '
        f'stroke="{stroke_col}" stroke-width="3.6" stroke-linecap="round"/>',
    )
    parts.append(
        f'<circle cx="{_score_x(q50, x0, plot_w):.1f}" cy="{cy:.1f}" r="5.2" '
        f'fill="{CANVAS_BG}" stroke="{stroke_col}" stroke-width="2.4"/>',
    )
    parts.extend(_metric_cells(model, cy, agentic))
    return parts


def render_leaderboard_svg(data: BaselineSummary) -> str:
    """Render the Image-1 leaderboard with a score spread and an aligned metrics table."""
    models = sorted(data["models"], key=lambda m: (-m["score_pct"], m["total_minutes"]))
    agentic = _agentic_data_present(data)
    width = LEADERBOARD_AGENTIC_WIDTH if agentic else 1280
    row_h = 62
    header_h = 158
    footer_h = 74
    height = header_h + row_h * len(models) + footer_h
    plot_x0 = 335
    plot_x1 = 685
    plot_w = plot_x1 - plot_x0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="{CANVAS_BG}"/>',
        f"<style>text {{ font-family: {FONT}; fill: {TEXT_COLOR}; }}</style>",
        f'<text x="36" y="46" font-size="28" font-weight="700">{html.escape(data["title"])}</text>',
        f'<text x="36" y="74" font-size="14" fill="{SUBTEXT_COLOR}">{html.escape(data["subtitle"])}</text>',
    ]
    parts.extend(_leaderboard_legend(models))
    parts.extend(
        _column_headers(AGENTIC_LEADERBOARD_COLS if agentic else LEADERBOARD_COLS),
    )
    top_y = header_h - 6
    bot_y = header_h + row_h * len(models) + 4
    parts.extend(_score_gridlines(plot_x0, plot_w, top_y, bot_y))
    for idx, model in enumerate(models):
        parts.extend(
            _leaderboard_row(
                model,
                idx,
                width,
                row_h,
                header_h,
                plot_x0,
                plot_w,
                agentic,
            ),
        )
    foot_y = bot_y + 42
    parts.append(
        f'<text x="36" y="{foot_y}" font-size="11.5" fill="{SUBTEXT_COLOR}">{html.escape(data["footnote"])}</text>',
    )
    parts.append(
        f'<text x="36" y="{foot_y + 18}" font-size="11" fill="{MUTED_COLOR}">'
        f"*Output tokens per task include reasoning tokens. Pass = 4/4 binary checks. "
        f"VM Wh covers active run window (n/a for API &amp; Strata).</text>",
    )
    parts.append("</svg>")
    return "\n".join(parts)


SCATTER_WIDTH = 1720
SCATTER_HEIGHT = 820
SCATTER_TOP = 132
SCATTER_BOTTOM = 620
SCATTER_LEFT = 78
SCATTER_GAP = 44
SCATTER_RIGHT = 36
SCATTER_BUBBLE_MIN = 11.0
SCATTER_BUBBLE_MAX = 24.0
SCATTER_LEGEND_STEP = 30
LOG_MIN = 1.0
PANEL_SPECS: tuple[tuple[str, str], ...] = (
    ("PANEL 1 — QUALITY VS DELIVERY TIME", "Total suite minutes (log scale)"),
    ("PANEL 2 — QUALITY VS OUTPUT TOKENS", "Total output tokens (log scale)"),
)


def _scatter_domain(values: list[float]) -> tuple[float, float]:
    """Return inclusive power-of-ten bounds around one positive measure."""
    positive = [max(value, LOG_MIN) for value in values] or [LOG_MIN]
    low = 10.0 ** math.floor(math.log10(min(positive)))
    high = 10.0 ** math.ceil(math.log10(max(positive)))
    return low, max(high, low * 10.0)


def _log_ticks(low: float, high: float) -> list[float]:
    """Return the power-of-ten ticks inside one log domain."""
    first = math.floor(math.log10(max(low, LOG_MIN)))
    last = math.ceil(math.log10(max(high, low * 10.0)))
    return [10.0**power for power in range(first, last + 1)]


def _log_mapper(
    low: float,
    high: float,
    px0: float,
    px1: float,
) -> Callable[[float], float]:
    """Return a log10 x mapper for one scatter panel."""
    start = math.log10(max(low, LOG_MIN))
    end = max(math.log10(max(high, low * 10.0)), start + 1.0)

    def map_value(value: float) -> float:
        scaled = math.log10(max(value, LOG_MIN))
        return px0 + (scaled - start) / (end - start) * (px1 - px0)

    return map_value


def _panel_geometry(width: int) -> tuple[tuple[float, float], ...]:
    """Return the x bounds of the two side-by-side panels."""
    panel_w = (width - SCATTER_LEFT - SCATTER_RIGHT - SCATTER_GAP) / 2
    first = SCATTER_LEFT
    second = first + panel_w + SCATTER_GAP
    return ((first, first + panel_w), (second, second + panel_w))


def _pareto_points(
    models: list[ModelRecord],
    values: list[float],
    mx: Callable[[float], float],
    my: Callable[[float], float],
) -> str:
    """Return the speed-versus-quality frontier points for one panel."""
    by_x = sorted(
        zip(models, values, strict=True),
        key=lambda pair: (pair[1], -pair[0]["score_pct"]),
    )
    frontier: list[tuple[ModelRecord, float]] = []
    best_score = -1.0
    for pair in by_x:
        if pair[0]["score_pct"] > best_score:
            frontier.append(pair)
            best_score = pair[0]["score_pct"]
    return " ".join(
        f"{mx(value):.1f},{my(model['score_pct']):.1f}" for model, value in frontier
    )


def _scatter_bubble_parts(
    model: ModelRecord,
    index: int,
    xs: list[float],
    my: Callable[[float], float],
    max_tokens: float,
) -> list[str]:
    """Draw one numbered bubble in each panel for one model."""
    color = MODEL_PALETTE[index % len(MODEL_PALETTE)]
    share = math.sqrt(max(0.0, model["total_output_tokens"]) / max_tokens)
    radius = SCATTER_BUBBLE_MIN + (SCATTER_BUBBLE_MAX - SCATTER_BUBBLE_MIN) * share
    cy = my(model["score_pct"])
    model_id = html.escape(model["id"], quote=True)
    parts: list[str] = []
    for px in xs:
        parts.append(
            f'<circle cx="{px:.1f}" cy="{cy:.1f}" r="{radius:.1f}" fill="{color}" '
            f'fill-opacity="0.82" stroke="{MANTLE_BG}" stroke-width="2" '
            f'data-bubble-index="{index + 1}" data-model-id="{model_id}"/>',
        )
        parts.append(
            f'<text x="{px:.1f}" y="{cy + 4:.1f}" font-size="11" font-weight="700" '
            f'fill="{MANTLE_BG}" text-anchor="middle" '
            f'data-number-index="{index + 1}">{index + 1}</text>',
        )
    return parts


def _scatter_panel(
    title: str,
    axis_label: str,
    values: list[float],
    models: list[ModelRecord],
    px0: float,
    px1: float,
    my: Callable[[float], float],
    max_tokens: float,
    panel_index: int,
) -> list[str]:
    """Render one log-x scatter panel with gridlines, bubbles, and a frontier."""
    low, high = _scatter_domain(values)
    mx = _log_mapper(low, high, px0, px1)
    py0, py1 = SCATTER_TOP, SCATTER_BOTTOM
    parts = [
        (
            f'<rect x="{px0 - 12}" y="{py0 - 34}" width="{px1 - px0 + 24}" '
            f'height="{py1 - py0 + 76}" rx="8" fill="{MANTLE_BG}" '
            f'stroke="{BORDER_COLOR}"/>'
        ),
        (
            f'<text x="{px0}" y="{py0 - 12}" font-size="13" font-weight="700" '
            f'fill="{SUBTEXT_COLOR}">{html.escape(title)}</text>'
        ),
    ]
    for tick in _log_ticks(low, high):
        xx = mx(tick)
        parts.append(
            f'<line x1="{xx:.1f}" y1="{py0}" x2="{xx:.1f}" y2="{py1}" '
            f'stroke="{BORDER_COLOR}" stroke-width="1" data-log-tick="{tick:.0f}"/>',
        )
        parts.append(
            f'<text x="{xx:.1f}" y="{py1 + 20}" font-size="11" fill="{MUTED_COLOR}" '
            f'text-anchor="middle">{html.escape(fmt_tokens(tick))}</text>',
        )
    for score in SCORE_TICKS:
        yy = my(score * 100)
        parts.append(
            f'<line x1="{px0}" y1="{yy:.1f}" x2="{px1}" y2="{yy:.1f}" '
            f'stroke="{BORDER_COLOR}" stroke-width="1"/>',
        )
        parts.append(
            f'<text x="{px0 - 10}" y="{yy + 4:.1f}" font-size="11" '
            f'fill="{MUTED_COLOR}" text-anchor="end">{int(score * 100)}</text>',
        )
    parts.extend(
        (
            (
                f'<line x1="{px0}" y1="{py1}" x2="{px1}" y2="{py1}" '
                f'stroke="{AXIS_COLOR}" stroke-width="1.3"/>'
            ),
            (
                f'<line x1="{px0}" y1="{py0}" x2="{px0}" y2="{py1}" '
                f'stroke="{AXIS_COLOR}" stroke-width="1.3"/>'
            ),
            (
                f'<text x="{(px0 + px1) / 2:.1f}" y="{py1 + 40}" font-size="12" '
                f'font-weight="600" fill="{SUBTEXT_COLOR}" text-anchor="middle">'
                f"{html.escape(axis_label)}</text>"
            ),
        ),
    )
    points = _pareto_points(models, values, mx, my)
    if len(points.split()) >= MIN_FRONTIER_POINTS:
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{MUTED_COLOR}" '
            f'stroke-width="1.8" stroke-dasharray="6,5" '
            f'data-panel-index="{panel_index}"/>',
        )
    xs = [mx(value) for value in values]
    for index, model in enumerate(models):
        parts.extend(
            _scatter_bubble_parts(model, index, [xs[index]], my, max_tokens),
        )
    return parts


def _numbered_legend(
    models: list[ModelRecord],
    columns: tuple[float, ...],
) -> list[str]:
    """Render the numbered model key below both scatter panels."""
    rows = math.ceil(len(models) / len(columns)) or 1
    parts = [
        (
            f'<text x="{SCATTER_LEFT}" y="{SCATTER_BOTTOM + 62}" font-size="13" '
            f'font-weight="700" fill="{SUBTEXT_COLOR}">NUMBERED MODELS</text>'
        ),
    ]
    for index, model in enumerate(models):
        column = index // rows
        row = index % rows
        x = columns[column]
        y = SCATTER_BOTTOM + 86 + row * SCATTER_LEGEND_STEP
        color = MODEL_PALETTE[index % len(MODEL_PALETTE)]
        label = html.escape(clip_text(model["label"], 46))
        detail = html.escape(
            f"{model['score_pct']:.1f}% · {model['total_minutes']:.1f}m · "
            f"{fmt_tokens(model['total_output_tokens'])}",
        )
        model_id = html.escape(model["id"], quote=True)
        parts.extend(
            (
                (
                    f'<circle cx="{x + 9}" cy="{y - 4}" r="9" fill="{color}" '
                    f'stroke="{MANTLE_BG}" stroke-width="1.5"/>'
                ),
                (
                    f'<text x="{x + 9}" y="{y}" font-size="10" font-weight="700" '
                    f'fill="{MANTLE_BG}" text-anchor="middle" '
                    f'data-legend-number="{index + 1}">{index + 1}</text>'
                ),
                (
                    f'<text x="{x + 26}" y="{y}" font-size="11.5" '
                    f'fill="{TEXT_COLOR}" data-legend-id="{model_id}">{label}</text>'
                ),
                (
                    f'<text x="{x + 26}" y="{y + 13}" font-size="10.5" '
                    f'fill="{MUTED_COLOR}">{detail}</text>'
                ),
            ),
        )
    return parts


def _scatter_footer(height: int) -> list[str]:
    """Return the shared legend and log-scale note at the canvas foot."""
    return [
        (
            f'<line x1="{SCATTER_LEFT}" y1="{height - 40}" x2="{SCATTER_LEFT + 14}" '
            f'y2="{height - 40}" stroke="{MUTED_COLOR}" stroke-width="1.8" '
            f'stroke-dasharray="4,3"/>'
        ),
        (
            f'<text x="{SCATTER_LEFT + 22}" y="{height - 36}" font-size="11" '
            f'fill="{SUBTEXT_COLOR}">Dashed = speed/quality frontier</text>'
        ),
        (
            f'<text x="{SCATTER_LEFT}" y="{height - 18}" font-size="11" '
            f'fill="{MUTED_COLOR}">Both x axes use log10 ticks so fast and slow runs '
            f"stay on one canvas; bubble numbers match the legend.</text>"
        ),
    ]


def render_log_scatter_svg(data: BaselineSummary) -> str:
    """Render two side-by-side log-x scatter panels with numbered bubbles."""
    models = data["models"]
    columns = _panel_geometry(SCATTER_WIDTH)
    legend_rows = math.ceil(len(models) / len(columns))
    height = max(
        SCATTER_HEIGHT,
        SCATTER_BOTTOM + 80 + legend_rows * SCATTER_LEGEND_STEP + 40,
    )
    min_y = 0.0
    max_y = 100.0

    def my(value: float) -> float:
        return SCATTER_BOTTOM - (value - min_y) / max(
            1.0,
            max_y - min_y,
        ) * (SCATTER_BOTTOM - SCATTER_TOP)

    minutes = [max(model["total_minutes"], LOG_MIN) for model in models]
    tokens = [max(float(model["total_output_tokens"]), LOG_MIN) for model in models]
    max_tokens = max(tokens) if tokens else LOG_MIN
    subtitle = (
        "Y: Score /100  ·  Bubbles numbered 1..N  ·  "
        "Bubble size: total output tokens (incl. reasoning)  ·  Top-left = best"
    )
    if note := concurrency_note(models):
        subtitle += f"  ·  {note}"
    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{SCATTER_WIDTH}" '
            f'height="{height}" viewBox="0 0 {SCATTER_WIDTH} {height}">'
        ),
        f'<rect width="{SCATTER_WIDTH}" height="{height}" fill="{CANVAS_BG}"/>',
        f"<style>text {{ font-family: {FONT}; fill: {TEXT_COLOR}; }}</style>",
        (
            f'<text x="{SCATTER_LEFT}" y="44" font-size="16" font-weight="700" '
            f'fill="{TEXT_COLOR}">— TWO-PANEL LOG SCATTER · QUALITY VS DELIVERY</text>'
        ),
        (
            f'<text x="{SCATTER_LEFT}" y="68" font-size="12.5" '
            f'fill="{MUTED_COLOR}">{html.escape(subtitle)}</text>'
        ),
    ]
    panel_values = (minutes, tokens)
    for index, ((title, axis_label), values) in enumerate(
        zip(PANEL_SPECS, panel_values, strict=True),
    ):
        px0, px1 = columns[index]
        parts.extend(
            _scatter_panel(
                title,
                axis_label,
                values,
                models,
                px0,
                px1,
                my,
                max_tokens,
                index,
            ),
        )
    parts.extend(_numbered_legend(models, (SCATTER_LEFT, columns[1][0])))
    parts.extend(_scatter_footer(height))
    parts.append("</svg>")
    return "\n".join(parts)


def render_frontier_svg(data: BaselineSummary) -> str:
    """Return the static frontier chart from the two-panel log scatter."""
    return render_log_scatter_svg(data)


def render_categories_svg(data: BaselineSummary) -> str:
    """Render per-dimension score bars, or an empty string when dimensions are absent."""
    models = data["models"]
    categories = sorted(
        {name for model in models for name in model.get("dimensions", {})},
    )
    if not categories:
        return ""
    width = 1240
    row_h = 46
    height = 120 + row_h * len(models) + 60
    slot = 150
    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">'
        ),
        f'<rect width="{width}" height="{height}" fill="{CANVAS_BG}"/>',
        f"<style>text {{ font-family: {FONT}; fill: {TEXT_COLOR}; }}</style>",
        (
            f'<text x="36" y="44" font-size="16" font-weight="700" '
            f'fill="{TEXT_COLOR}">— CATEGORY SCORES BY MODEL</text>'
        ),
    ]
    for col, category in enumerate(categories):
        parts.append(
            f'<text x="{320 + col * slot}" y="86" font-size="11" '
            f'fill="{SUBTEXT_COLOR}">{html.escape(category)}</text>',
        )
    for row, model in enumerate(models):
        y = 120 + row * row_h
        parts.append(
            f'<text x="36" y="{y + 16}" font-size="11.5" '
            f'fill="{TEXT_COLOR}">{html.escape(clip_text(model["label"], 34))}</text>',
        )
        stats_by_category = model.get("dimensions", {})
        for col, category in enumerate(categories):
            stats = stats_by_category.get(category)
            if stats is None:
                continue
            x = 320 + col * slot
            score = float(stats["score_pct"])
            color = MODEL_PALETTE[col % len(MODEL_PALETTE)]
            parts.append(
                f'<rect x="{x}" y="{y}" width="120" height="16" rx="3" '
                f'fill="{BORDER_COLOR}"/>',
            )
            parts.append(
                f'<rect x="{x}" y="{y}" width="{120 * max(0.0, min(score, 100.0)) / 100:.1f}" '
                f'height="16" rx="3" fill="{color}" '
                f'data-category="{html.escape(category, quote=True)}" '
                f'data-model-id="{html.escape(model["id"], quote=True)}"/>',
            )
            parts.append(
                f'<text x="{x + 126}" y="{y + 13}" font-size="10.5" '
                f'fill="{MUTED_COLOR}">{score:.0f}%</text>',
            )
    parts.append("</svg>")
    return "\n".join(parts)


def render_interactive_html(data: BaselineSummary) -> str:
    """Render the interactive scatter HTML with checkboxes and axis selectors."""
    payload = json.dumps(data)
    effort_options = ['<option value="all" selected>All efforts</option>']
    effort_options.extend(
        f'<option value="{html.escape(effort)}">{html.escape(effort)}</option>'
        for effort in distinct_efforts(data["models"])
    )
    concurrency_options = ['<option value="all" selected>All concurrency</option>']
    concurrency_options.extend(
        f'<option value="{value}">c={value}</option>'
        for value in distinct_concurrencies(data["models"])
    )
    subtitle_note = concurrency_note(data["models"])
    if subtitle_note:
        subtitle_note = "  ·  " + subtitle_note
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{html.escape(data["title"])}</title>
<style>
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", DejaVu Sans, sans-serif; background: #1E1E2E; color: #CDD6F4; }}
  .layout {{ display: flex; min-height: 100vh; }}
  .sidebar {{ width: 300px; background: #181825; border-right: 1px solid #313244; padding: 20px; box-sizing: border-box; }}
  .sidebar h2 {{ font-size: 13px; letter-spacing: 0.06em; color: #A6ADC8; margin: 0 0 14px 0; }}
  .model-item {{ display: flex; align-items: flex-start; gap: 10px; padding: 8px 6px; border-radius: 6px; cursor: pointer; }}
  .model-item:hover {{ background: #24273A; }}
  .swatch {{ width: 14px; height: 14px; border-radius: 3px; margin-top: 2px; flex-shrink: 0; }}
  .main {{ flex: 1; padding: 24px 32px; box-sizing: border-box; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 16px; align-items: center; margin-bottom: 18px; }}
  .controls label {{ font-size: 13px; font-weight: 600; color: #A6ADC8; display: flex; align-items: center; gap: 6px; }}
  .controls select {{ padding: 6px 10px; border: 1px solid #313244; border-radius: 6px; background: #24273A; color: #CDD6F4; font-size: 13px; }}
  #chart {{ width: 100%; max-width: 960px; height: 520px; background: #181825; border: 1px solid #313244; border-radius: 8px; }}
  .tooltip {{ position: fixed; pointer-events: none; background: rgba(24,24,37,0.96); color: #CDD6F4; border: 1px solid #585B70; padding: 10px 12px; border-radius: 6px; font-size: 12px; line-height: 1.5; display: none; z-index: 99; max-width: 320px; }}
  table {{ border-collapse: collapse; margin-top: 22px; width: 100%; max-width: 960px; background: #181825; border: 1px solid #313244; font-size: 13px; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #313244; text-align: right; }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ background: #24273A; color: #A6ADC8; font-weight: 600; }}
  tr.api-row {{ background: #1F2B46; }}
</style>
</head>
<body>
<div class="layout">
  <aside class="sidebar">
    <h2>MODELS</h2>
    <div id="model-list"></div>
    <hr style="border:none;border-top:1px solid #313244;margin:16px 0"/>
    <label style="font-size:12.5px;display:flex;align-items:center;gap:8px;cursor:pointer">
      <input type="checkbox" id="show-dims" checked/> Show per-dimension points
    </label>
  </aside>
  <main class="main">
    <h1 style="margin:0 0 4px 0;font-size:22px">{html.escape(data["title"])}</h1>
    <div style="color:#A6ADC8;font-size:13px;margin-bottom:16px">{html.escape(data["subtitle"])}{html.escape(subtitle_note)}</div>
    <div class="controls">
      <label>Effort:
        <select id="effort-filter">
          {"".join(effort_options)}
        </select>
      </label>
      <label>Concurrency:
        <select id="concurrency-filter">
          {"".join(concurrency_options)}
        </select>
      </label>
      <label>X:
        <select id="x-axis">
          <option value="total_minutes" selected>Total Minutes</option>
          <option value="batch_minutes">Batch Minutes</option>
          <option value="min_per_task">Minutes / Task</option>
          <option value="median_task_s">Median Task (s)</option>
          <option value="total_turns">Total Turns</option>
          <option value="avg_turns">Avg Turns</option>
          <option value="cost_usd">Cost ($)</option>
          <option value="avg_ttft_ms">Avg TTFT (ms)</option>
          <option value="eff_tok_s">Effective tok/s</option>
        </select>
      </label>
      <label>Y:
        <select id="y-axis">
          <option value="score_pct" selected>Score /100</option>
          <option value="pass_pct">Pass Rate (%)</option>
          <option value="auto_score_pct">Auto Score (%)</option>
        </select>
      </label>
      <label>SIZE:
        <select id="size-axis">
          <option value="total_output_tokens" selected>Output Tokens</option>
          <option value="total_reasoning_tokens">Reasoning Tokens</option>
          <option value="avg_turns">Avg Turns</option>
          <option value="cost_usd">Cost ($)</option>
          <option value="wh">Energy (Wh)</option>
        </select>
      </label>
    </div>
    <svg id="chart" viewBox="0 0 920 500"></svg>
    <table id="summary-table"></table>
  </main>
</div>
<div class="tooltip" id="tooltip"></div>
<script>
const DATA = {payload};
const PALETTE = {json.dumps(MODEL_PALETTE)};
const enabled = new Set(DATA.models.map(m => m.id));
const listEl = document.getElementById("model-list");
DATA.models.forEach((m, idx) => {{
  const color = PALETTE[idx % PALETTE.length];
  const label = document.createElement("label");
  label.className = "model-item";
  const extra = agenticLines(m).join(" · ");
  const extraLine = extra ? `<div style="font-size:11px;color:#7F849C">${{extra}}</div>` : "";
  label.innerHTML = `<input type="checkbox" checked data-id="${{m.id}}"/><span class="swatch" style="background:${{color}}"></span><div><div style="font-weight:700;font-size:13px">${{m.label}}</div><div style="font-size:11.5px;color:#A6ADC8">${{m.score_pct.toFixed(1)}}% · ${{m.total_minutes.toFixed(1)}} min</div>${{extraLine}}</div>`;
  label.querySelector("input").addEventListener("change", (e) => {{
    if (e.target.checked) enabled.add(m.id); else enabled.delete(m.id);
    draw();
  }});
  listEl.appendChild(label);
}});

const tip = document.getElementById("tooltip");
function showTip(e, htmlText) {{
  tip.innerHTML = htmlText;
  tip.style.display = "block";
  tip.style.left = (e.clientX + 14) + "px";
  tip.style.top = (e.clientY + 14) + "px";
}}
function hideTip() {{ tip.style.display = "none"; }}

function axisValue(m, key) {{
  return key === "avg_turns" ? (m.avg_turns ?? m.avg_requests) : m[key];
}}
function agenticLines(m) {{
  const parts = [];
  if (m.auto_score_pct != null) parts.push(`Auto: ${{m.auto_score_pct.toFixed(1)}}%`);
  if (m.not_compiling != null) parts.push(`Not comp: ${{m.not_compiling}}`);
  if (m.no_patch != null) parts.push(`No patch: ${{m.no_patch}}`);
  const reqs = axisValue(m, "avg_turns");
  if (reqs != null) parts.push(`Avg turns: ${{reqs.toFixed(1)}}`);
  if (m.concurrency != null) parts.push(`c=${{m.concurrency}}`);
  if (m.avg_iters != null) parts.push(`Iters: ${{m.avg_iters.toFixed(1)}}`);
  if (m.batch_minutes != null) parts.push(`Batch: ${{m.batch_minutes.toFixed(1)}} min`);
  if (m.cost_usd != null) parts.push(`Cost: $${{m.cost_usd.toFixed(2)}}`);
  if (m.tool_errors != null) parts.push(`Tool err: ${{m.tool_errors}}`);
  return parts;
}}

function draw() {{
  const xKey = document.getElementById("x-axis").value;
  const yKey = document.getElementById("y-axis").value;
  const sKey = document.getElementById("size-axis").value;
  const showDims = document.getElementById("show-dims").checked;
  const effort = document.getElementById("effort-filter").value;
  const concurrency = document.getElementById("concurrency-filter").value;
  const active = DATA.models.filter(m => enabled.has(m.id) && (effort === "all" || (m.effort || "") === effort) && (concurrency === "all" || String(m.concurrency ?? "") === concurrency));
  const svg = document.getElementById("chart");
  const W = 920, H = 500, px0 = 76, py0 = 36, px1 = W - 40, py1 = H - 56;
  const pw = px1 - px0, ph = py1 - py0;
  const xVals = active.map(m => axisValue(m, xKey) ?? 0);
  const maxX = Math.max(...xVals, 1) * 1.18;
  const maxS = Math.max(...active.map(m => axisValue(m, sKey) ?? 1), 1);
  const mx = v => px0 + (v / maxX) * pw;
  const my = v => py1 - (v / 100) * ph;
  const mr = v => 10 + 22 * Math.sqrt(Math.max(0, v ?? 0) / maxS);

  let out = "";
  for (let y = 0; y <= 100; y += 20) {{
    const yy = my(y);
    out += `<line x1="${{px0}}" y1="${{yy}}" x2="${{px1}}" y2="${{yy}}" stroke="#313244"/>`;
    out += `<text x="${{px0-10}}" y="${{yy+4}}" font-size="11.5" fill="#7F849C" text-anchor="end">${{y}}</text>`;
  }}
  for (let i = 0; i <= 5; i++) {{
    const xv = maxX * i / 5;
    const xx = mx(xv);
    out += `<line x1="${{xx}}" y1="${{py0}}" x2="${{xx}}" y2="${{py1}}" stroke="#313244"/>`;
    out += `<text x="${{xx}}" y="${{py1+20}}" font-size="11.5" fill="#7F849C" text-anchor="middle">${{xv.toFixed(1)}}</text>`;
  }}
  out += `<line x1="${{px0}}" y1="${{py1}}" x2="${{px1}}" y2="${{py1}}" stroke="#585B70"/>`;
  out += `<line x1="${{px0}}" y1="${{py0}}" x2="${{px0}}" y2="${{py1}}" stroke="#585B70"/>`;

  active.forEach((m) => {{
    const idx = DATA.models.findIndex(x => x.id === m.id);
    const color = PALETTE[idx % PALETTE.length];
    if (showDims && xKey === "total_minutes" && yKey === "score_pct") {{
      Object.entries(m.dimensions || {{}}).forEach(([dn, ds]) => {{
        out += `<circle cx="${{mx(ds.minutes)}}" cy="${{my(ds.score_pct)}}" r="5" fill="${{color}}" fill-opacity="0.35" stroke="${{color}}" class="pt" data-tip="<b>${{m.label}} · ${{dn}}</b><br/>Score: ${{ds.score_pct.toFixed(1)}}%<br/>Time: ${{ds.minutes.toFixed(2)}} min"/>`;
      }});
    }}
    const cx = mx(axisValue(m, xKey) ?? 0), cy = my(axisValue(m, yKey) ?? 0), r = mr(axisValue(m, sKey) ?? 0);
    const whText = m.wh != null ? `${{m.wh.toFixed(1)}} Wh` : "n/a";
    const extra = agenticLines(m);
    const extraLine = extra.length ? `<br/>${{extra.join(" · ")}}` : "";
    const info = `<b>${{m.label}}</b><br/>Score: ${{m.score_pct.toFixed(1)}}% (${{m.pass_count}}/${{m.graded_count}} pass)<br/>Total time: ${{m.total_minutes.toFixed(1)}} min (${{m.min_per_task.toFixed(2)}} min/task)<br/>Output: ${{(m.total_output_tokens/1000).toFixed(1)}}k tok (${{m.reasoning_pct.toFixed(0)}}% reasoning)<br/>Speed: ${{m.eff_tok_s.toFixed(1)}} tok/s · TTFT: ${{m.avg_ttft_ms.toFixed(0)}} ms<br/>Turns: ${{m.total_turns}} · Energy: ${{whText}}${{extraLine}}`;
    out += `<circle cx="${{cx}}" cy="${{cy}}" r="${{r}}" fill="${{color}}" fill-opacity="0.72" stroke="#CDD6F4" stroke-width="1.4" class="pt" data-tip="${{info.replace(/"/g, '&quot;')}}"/>`;
    out += `<text x="${{cx + r + 6}}" y="${{cy + 4}}" font-size="12" font-weight="700" fill="#CDD6F4">${{m.label}}</text>`;
  }});
  svg.innerHTML = out;
  svg.querySelectorAll(".pt").forEach(el => {{
    el.addEventListener("mousemove", e => showTip(e, el.dataset.tip));
    el.addEventListener("mouseleave", hideTip);
  }});

  const tbl = document.getElementById("summary-table");
  tbl.innerHTML = `<thead><tr><th>Model</th><th>Score</th><th>Pass (4/4)</th><th>Total Min</th><th>Min/Task</th><th>Out Tok (Reas %)</th><th>Eff tok/s</th><th>TTFT ms</th><th>Turns</th><th>Wh (VM)</th></tr></thead><tbody>` +
    active.map(m => `<tr class="${{m.kind === "api" ? "api-row" : ""}}"><td><b>${{m.label}}</b></td><td>${{m.score_pct.toFixed(1)}}%</td><td>${{m.pass_count}}/${{m.graded_count}}</td><td>${{m.total_minutes.toFixed(1)}}</td><td>${{m.min_per_task.toFixed(2)}}</td><td>${{(m.total_output_tokens/1000).toFixed(1)}}k (${{m.reasoning_pct.toFixed(0)}}%)</td><td>${{m.eff_tok_s.toFixed(1)}}</td><td>${{m.avg_ttft_ms.toFixed(0)}}</td><td>${{m.total_turns}}</td><td>${{m.wh != null ? m.wh.toFixed(1) : "n/a"}}</td></tr>`).join("") +
    `</tbody>`;
}}

["effort-filter", "concurrency-filter", "x-axis", "y-axis", "size-axis", "show-dims"].forEach(id => document.getElementById(id).addEventListener("change", draw));
draw();
</script>
</body>
</html>
"""


def resolve_rsvg(explicit: str | None) -> str | None:
    """Return an executable rsvg-convert path, or None when none is available."""
    return shutil.which(explicit or "rsvg-convert")


def render_png(rsvg: str, svg: Path, png: Path) -> None:
    """Convert one SVG to PNG with an argument list and no shell."""
    subprocess.run(
        [rsvg, f"--zoom={PNG_ZOOM}", "-o", str(png), str(svg)],
        check=True,
        timeout=PNG_TIMEOUT_SECONDS,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for the chart generator."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="path to the baseline summary JSON")
    parser.add_argument("out_dir", type=Path, help="directory for the chart files")
    parser.add_argument(
        "--rsvg-bin",
        default=None,
        help="rsvg-convert path; default: PATH lookup",
    )
    parser.add_argument(
        "--svg-only",
        action="store_true",
        help="write SVG and HTML only",
    )
    return parser


def _write_svg_pair(
    data: BaselineSummary,
    out_dir: Path,
    suffix: str,
) -> tuple[Path, Path]:
    """Write one leaderboard and one frontier SVG with a shared filename suffix."""
    leaderboard_svg = out_dir / f"leaderboard{suffix}.svg"
    frontier_svg = out_dir / f"frontier{suffix}.svg"
    leaderboard_svg.write_text(render_leaderboard_svg(data), encoding="utf-8")
    frontier_svg.write_text(render_frontier_svg(data), encoding="utf-8")
    return leaderboard_svg, frontier_svg


def main(argv: list[str] | None = None) -> int:
    """Write both chart styles and one chart pair per effort or concurrency tier."""
    args = build_parser().parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    data: BaselineSummary = json.loads(args.summary.read_text(encoding="utf-8"))

    combined = _write_svg_pair(data, args.out_dir, "")
    leaderboard_svg, frontier_svg = combined
    frontier_html = args.out_dir / "frontier.html"
    frontier_html.write_text(render_interactive_html(data), encoding="utf-8")
    print(f"wrote: {leaderboard_svg}, {frontier_svg}, {frontier_html}")

    svg_pairs = [("combined", *combined)]
    efforts = distinct_efforts(data["models"])
    if len(efforts) > 1:
        for effort in efforts:
            tier_models = [
                model for model in data["models"] if model.get("effort") == effort
            ]
            tier_data = cast("BaselineSummary", {**data, "models": tier_models})
            suffix = f"-{effort_slug(effort)}"
            tier_pair = _write_svg_pair(tier_data, args.out_dir, suffix)
            svg_pairs.append((effort, *tier_pair))
            print(f"wrote {effort}: {tier_pair[0]}, {tier_pair[1]}")

    concurrencies = distinct_concurrencies(data["models"])
    if len(concurrencies) > 1:
        for value in concurrencies:
            batch_models = [
                model for model in data["models"] if model.get("concurrency") == value
            ]
            batch_data = cast("BaselineSummary", {**data, "models": batch_models})
            suffix = f"-{concurrency_slug(value)}"
            batch_pair = _write_svg_pair(batch_data, args.out_dir, suffix)
            svg_pairs.append((f"concurrency {value}", *batch_pair))
            print(f"wrote concurrency {value}: {batch_pair[0]}, {batch_pair[1]}")

    if args.svg_only:
        print("svg-only: PNG rendering skipped")
        return 0

    rsvg = resolve_rsvg(args.rsvg_bin)
    if rsvg is None:
        print(
            "rsvg-convert not found: PNG rendering skipped; pass --rsvg-bin to set its path",
        )
        return 0

    for label, board_svg, scatter_svg in svg_pairs:
        leaderboard_png = board_svg.with_suffix(".png")
        frontier_png = scatter_svg.with_suffix(".png")
        render_png(rsvg, board_svg, leaderboard_png)
        render_png(rsvg, scatter_svg, frontier_png)
        print(f"rendered {label}: {leaderboard_png}, {frontier_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
