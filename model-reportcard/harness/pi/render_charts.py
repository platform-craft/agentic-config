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
from typing import NamedTuple, NotRequired, TypedDict, cast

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


class BubbleLabel(NamedTuple):
    """Geometry and text for one frontier bubble label."""

    model_id: str
    cx: float
    cy: float
    r: float
    short: str
    detail: str


class LabelCandidate(NamedTuple):
    """One non-overlapping candidate slot for a bubble label."""

    lx: float
    ly1: float
    ly2: float
    anchor: str
    staggered: bool
    connector: tuple[tuple[float, float], tuple[float, float]] | None


LabelBox = tuple[float, float, float, float]


def bubble_box(label: BubbleLabel) -> LabelBox:
    """Return the padded bounding box of one drawn frontier bubble."""
    return (
        label.cx - label.r - BUBBLE_BOX_PAD,
        label.cy - label.r - BUBBLE_BOX_PAD,
        label.cx + label.r + BUBBLE_BOX_PAD,
        label.cy + label.r + BUBBLE_BOX_PAD,
    )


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


def split_outliers(
    models: list[ModelRecord],
) -> tuple[list[ModelRecord], list[ModelRecord]]:
    """Keep one extreme delivery-time stall from flattening the scatter's x axis."""
    if len(models) < OUTLIER_MIN_MODELS:
        return models, []
    times = sorted(model["total_minutes"] for model in models)
    reference = times[-2]
    if reference <= 0.0:
        return models, []
    threshold = OUTLIER_RATIO * reference
    healthy = [model for model in models if model["total_minutes"] <= threshold]
    outliers = [model for model in models if model["total_minutes"] > threshold]
    if not healthy or not outliers:
        return models, []
    return healthy, outliers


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


def _frontier_axes(
    mx: Callable[[float], float],
    my: Callable[[float], float],
    px0: float,
    py0: float,
    px1: float,
    py1: float,
    min_y: float,
    max_y: float,
    max_x: float,
    height: int,
) -> list[str]:
    """Build the gridlines, axis lines, and axis labels for the scatter."""
    parts: list[str] = []
    y_step = 10 if (max_y - min_y) <= GRID_SINGLE_STEP_MAX else 20
    y_val = min_y
    while y_val <= max_y + 0.01:
        yy = my(y_val)
        parts.append(
            f'<line x1="{px0}" y1="{yy:.1f}" x2="{px1}" y2="{yy:.1f}" stroke="{BORDER_COLOR}" stroke-width="1"/>',
        )
        parts.append(
            f'<text x="{px0 - 12}" y="{yy + 4:.1f}" font-size="12" fill="{MUTED_COLOR}" text-anchor="end">{int(y_val)}</text>',
        )
        y_val += y_step

    x_ticks = 5
    for i in range(x_ticks + 1):
        xv = max_x * i / x_ticks
        xx = mx(xv)
        parts.append(
            f'<line x1="{xx:.1f}" y1="{py0}" x2="{xx:.1f}" y2="{py1}" stroke="{BORDER_COLOR}" stroke-width="1"/>',
        )
        parts.append(
            f'<text x="{xx:.1f}" y="{py1 + 22}" font-size="12" fill="{MUTED_COLOR}" text-anchor="middle">{xv:.1f}m</text>',
        )

    parts.append(
        f'<line x1="{px0}" y1="{py1}" x2="{px1}" y2="{py1}" stroke="{AXIS_COLOR}" stroke-width="1.3"/>',
    )
    parts.append(
        f'<line x1="{px0}" y1="{py0}" x2="{px0}" y2="{py1}" stroke="{AXIS_COLOR}" stroke-width="1.3"/>',
    )
    parts.append(
        f'<text x="{(px0 + px1) / 2:.1f}" y="{height - 26}" font-size="13" font-weight="600" '
        f'fill="{SUBTEXT_COLOR}" text-anchor="middle">Total Suite Delivery Time (minutes)</text>',
    )
    parts.append(
        f'<text x="{px0 - 50}" y="{(py0 + py1) / 2:.1f}" font-size="13" font-weight="600" fill="{SUBTEXT_COLOR}" '
        f'text-anchor="middle" transform="rotate(-90 {px0 - 50} {(py0 + py1) / 2:.1f})">Score /100</text>',
    )
    return parts


def _pareto_polyline(
    models: list[ModelRecord],
    mx: Callable[[float], float],
    my: Callable[[float], float],
) -> list[str]:
    """Build the dashed speed-versus-quality frontier when two or more models define it."""
    by_time = sorted(models, key=lambda m: (m["total_minutes"], -m["score_pct"]))
    frontier: list[ModelRecord] = []
    best_score = -1.0
    for model in by_time:
        if model["score_pct"] > best_score:
            frontier.append(model)
            best_score = model["score_pct"]
    if len(frontier) < MIN_FRONTIER_POINTS:
        return []
    pts = " ".join(
        f"{mx(m['total_minutes']):.1f},{my(m['score_pct']):.1f}" for m in frontier
    )
    return [
        f'<polyline points="{pts}" fill="none" stroke="{MUTED_COLOR}" stroke-width="1.8" stroke-dasharray="6,5"/>',
    ]


def _frontier_agentic_bits(model: ModelRecord) -> list[str]:
    """Return the agentic telemetry labels present for one model."""
    bits: list[str] = []
    if (value := model.get("auto_score_pct")) is not None:
        bits.append(f"Auto {value:.1f}%")
    if "not_compiling" in model:
        bits.append(f"Not comp {model['not_compiling']}")
    if "no_patch" in model:
        bits.append(f"No patch {model['no_patch']}")
    if "avg_turns" in model or "avg_requests" in model:
        bits.append(f"Turns {avg_requests(model):.1f}")
    if (value := model.get("concurrency")) is not None:
        bits.append(f"c={value}")
    if (value := model.get("avg_iters")) is not None:
        bits.append(f"Iters {value:.1f}")
    if (value := model.get("batch_minutes")) is not None:
        bits.append(f"Batch {value:.1f}m")
    if (value := model.get("cost_usd")) is not None:
        bits.append(f"Cost ${value:.2f}")
    if "tool_errors" in model:
        bits.append(f"Tool err {model['tool_errors']}")
    return bits


def _label_width(text: str, font_size: float, bold: bool = False) -> float:
    """Estimate one label line's width from its character count."""
    return len(text) * font_size * (BOLD_CHAR_WIDTH if bold else REGULAR_CHAR_WIDTH)


def _label_box(
    lx: float,
    ly1: float,
    ly2: float,
    width: float,
    anchor: str,
) -> LabelBox:
    """Return the bounding box of a two-line label at one candidate slot."""
    if anchor == "middle":
        x0, x1 = lx - width / 2, lx + width / 2
    elif anchor == "end":
        x0, x1 = lx - width, lx
    else:
        x0, x1 = lx, lx + width
    return (x0, ly1 - 12, x1, ly2 + 3)


def _boxes_overlap(a: LabelBox, b: LabelBox) -> bool:
    """Return whether two label boxes touch within a small padding."""
    return (
        a[0] - LABEL_PAD < b[2]
        and b[0] - LABEL_PAD < a[2]
        and a[1] - LABEL_PAD < b[3]
        and b[1] - LABEL_PAD < a[3]
    )


def _bubble_label_candidates(
    cx: float,
    cy: float,
    r: float,
    px0: float,
    px1: float,
    width: float,
) -> list[LabelCandidate]:
    """Build near-bubble label slots: below, above, right, then left."""
    half = width / 2
    min_lx, max_lx = px0 + half + 2, px1 - half - 2

    def clamp_lx(value: float) -> float:
        return max(min_lx, min(max_lx, value))

    xs = (0, -40, 40, -80, 80, -120, 120)
    cands: list[LabelCandidate] = []
    # Below the bubble first, then progressively farther down for stagger.
    for dy in (16, 30, 44, 58, 72, 90, 110, 135, 160, 190, 225, 265, 310, 360, 420):
        for dx in xs:
            ly1 = cy + r + dy
            ly2 = ly1 + LABEL_LINE_GAP
            lx = clamp_lx(cx + dx)
            connector = None
            if dy != DIRECT_BELOW_GAP or dx != 0:
                connector = ((cx, cy + r), (lx, ly1 - 12))
            cands.append(
                LabelCandidate(
                    lx,
                    ly1,
                    ly2,
                    "middle",
                    connector is not None,
                    connector,
                ),
            )
    # Above the bubble. Out-of-plot slots are dropped by the caller.
    for dy in (8, 22, 36, 50, 68, 90, 115, 145, 180, 220, 265, 315, 370):
        for dx in xs:
            ly2 = cy - r - dy
            ly1 = ly2 - LABEL_LINE_GAP
            lx = clamp_lx(cx + dx)
            connector = ((cx, cy - r), (lx, ly2 + 3))
            cands.append(LabelCandidate(lx, ly1, ly2, "middle", True, connector))
    # Directly right, then left, of the bubble.
    for dy in (0, -20, 20, -40, 40, -64, 64):
        ly1, ly2 = cy + dy - 2, cy + dy + 12
        cands.append(
            LabelCandidate(
                cx + r + 8,
                ly1,
                ly2,
                "start",
                True,
                ((cx + r, cy), (cx + r + 6, cy)),
            ),
        )
        cands.append(
            LabelCandidate(
                cx - r - 8,
                ly1,
                ly2,
                "end",
                True,
                ((cx - r, cy), (cx - r - 6, cy)),
            ),
        )
    return cands


def _grid_label_candidates(
    cx: float,
    cy: float,
    r: float,
    px0: float,
    py0: float,
    px1: float,
    py1: float,
    width: float,
) -> list[LabelCandidate]:
    """Build a full-plot lattice of slots, ordered nearest to the bubble first."""
    half = width / 2
    min_lx = px0 + half + 2
    grid: list[tuple[float, LabelCandidate]] = []
    row_h = LABEL_LINE_GAP + 18 + LABEL_PAD + 4
    gy = py0 + 20
    while gy + LABEL_LINE_GAP + 3 <= py1:
        gx = min_lx
        while gx + half + 2 <= px1:
            ly1, ly2 = gy, gy + LABEL_LINE_GAP
            far = abs(gx - cx) > r + half or abs(gy - cy) > r + 20
            connector = ((cx, cy), (gx, gy - 4)) if far else None
            grid.append(
                (
                    (gx - cx) ** 2 + (gy - cy) ** 2,
                    LabelCandidate(gx, ly1, ly2, "middle", far, connector),
                ),
            )
            gx += width + 12
        gy += row_h
    grid.sort(key=lambda item: item[0])
    return [cand for _, cand in grid]


def _box_in_plot(box: LabelBox, px0: float, py0: float, px1: float, py1: float) -> bool:
    """Return whether a label box lies wholly inside the plot rectangle."""
    return px0 <= box[0] and box[2] <= px1 and py0 <= box[1] and box[3] <= py1


def _pick_label_slot(
    label: BubbleLabel,
    px0: float,
    py0: float,
    px1: float,
    py1: float,
    placed: list[LabelBox],
) -> tuple[LabelCandidate, LabelBox]:
    """Pick the first in-plot label slot that misses every placed label box."""
    width = max(
        _label_width(label.short, 12.5, bold=True),
        _label_width(label.detail, 11.0),
    )
    cx, cy, r = label.cx, label.cy, label.r
    cands = _bubble_label_candidates(cx, cy, r, px0, px1, width)
    cands.extend(_grid_label_candidates(cx, cy, r, px0, py0, px1, py1, width))
    for cand in cands:
        box = _label_box(cand.lx, cand.ly1, cand.ly2, width, cand.anchor)
        if not _box_in_plot(box, px0, py0, px1, py1):
            continue
        if any(_boxes_overlap(box, used) for used in placed):
            continue
        return cand, box
    # Last resort for a pathologically full plot: scan a fine lattice for any
    # slot that still misses every occupied box, including the bubble boxes.
    row_h = LABEL_LINE_GAP + LABEL_PAD + 6
    gy = py0 + 4
    while gy + LABEL_LINE_GAP + 3 <= py1:
        gx = px0 + width / 2 + 2
        while gx + width / 2 + 2 <= px1:
            box = _label_box(gx, gy, gy + LABEL_LINE_GAP, width, "middle")
            if not any(_boxes_overlap(box, used) for used in placed):
                cand = LabelCandidate(
                    gx,
                    gy,
                    gy + LABEL_LINE_GAP,
                    "middle",
                    True,
                    ((cx, cy + r), (gx, gy - 12)),
                )
                return cand, box
            gx += width + 8
        gy += row_h
    # No free slot exists. Keep the label inside the plot rather than drop it.
    rows = max(1, int((py1 - py0) / GRID_ROW_STEP))
    ly1 = min(py0 + 14 + len(placed) % rows * GRID_ROW_STEP, py1 - LABEL_LINE_GAP - 3)
    lx = max(px0 + width / 2 + 2, min(px1 - width / 2 - 2, cx))
    cand = LabelCandidate(
        lx,
        ly1,
        ly1 + LABEL_LINE_GAP,
        "middle",
        True,
        ((cx, cy + r), (lx, ly1 - 12)),
    )
    return cand, _label_box(lx, ly1, cand.ly2, width, "middle")


def _label_parts(label: BubbleLabel, cand: LabelCandidate) -> list[str]:
    """Build the optional connector and the two lines of one bubble label."""
    parts: list[str] = []
    if cand.connector is not None:
        (x0, y0), (x1, y1) = cand.connector
        parts.append(
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
            f'stroke="{AXIS_COLOR}" stroke-width="1" '
            f'data-connector="{html.escape(label.model_id)}"/>',
        )
    parts.append(
        f'<text x="{cand.lx:.1f}" y="{cand.ly1:.1f}" font-size="12.5" font-weight="700" '
        f'text-anchor="{cand.anchor}" data-label-id="{html.escape(label.model_id)}">'
        f"{html.escape(label.short)}</text>",
    )
    parts.append(
        f'<text x="{cand.lx:.1f}" y="{cand.ly2:.1f}" font-size="11" fill="{SUBTEXT_COLOR}" '
        f'text-anchor="{cand.anchor}" data-label-id="{html.escape(label.model_id)}">'
        f"{html.escape(label.detail)}</text>",
    )
    return parts


def _frontier_model(
    model: ModelRecord,
    idx: int,
    mx: Callable[[float], float],
    my: Callable[[float], float],
    mr: Callable[[float], float],
    sidebar_step: int,
    compact: bool,
    dense: bool,
    show_bubble: bool,
) -> tuple[list[str], BubbleLabel | None]:
    """Build one sidebar entry and optional bubble, plus any pending bubble label."""
    color = MODEL_PALETTE[idx % len(MODEL_PALETTE)]
    if dense:
        sy = SIDEBAR_TOP_DENSE + idx * sidebar_step
        offsets = (0, 12, 22, 31)
        fonts = (11.0, 9.0, 8.5, 8.0)
        name = clip_text(model["label"], 38)
        clip_limit = 36
    elif compact:
        sy = SIDEBAR_TOP_COMPACT + idx * sidebar_step
        offsets = (0, 14, 27, 40)
        fonts = (12.0, 10.0, 9.5, 9.0)
        name = clip_text(model["label"], 40)
        clip_limit = SIDEBAR_CLIP_CHARS
    else:
        sy = SIDEBAR_TOP_FULL + idx * sidebar_step
        offsets = (0, 18, 34, 50)
        fonts = (13.0, 11.5, 11.0, 10.0)
        name = model["label"]
        clip_limit = SIDEBAR_CLIP_CHARS
    wh_label = f"{model['wh']:.1f}" if model.get("wh") is not None else "n/a"
    line2 = (
        f"Score {model['score_pct']:.1f} · {model['total_minutes']:.1f} min · "
        f"{fmt_tokens(model['total_output_tokens'])} out"
    )
    line3 = (
        f"{model['eff_tok_s']:.0f} tok/s · {model['reasoning_pct']:.0f}% reas · "
        f"Wh: {wh_label}"
    )
    line4 = " · ".join(b for b in _frontier_agentic_bits(model) if not b.endswith(" 0"))
    if compact:
        line2, line3, line4 = (
            clip_text(line, clip_limit) for line in (line2, line3, line4)
        )
    parts = [
        f'<rect x="34" y="{sy - 11}" width="14" height="14" rx="3" fill="{color}"/>',
        (
            f'<text x="56" y="{sy}" font-size="{fonts[0]}" font-weight="700">'
            f"{html.escape(name)}</text>"
        ),
        (
            f'<text x="56" y="{sy + offsets[1]}" font-size="{fonts[1]}" '
            f'fill="{SUBTEXT_COLOR}">{html.escape(line2)}</text>'
        ),
        (
            f'<text x="56" y="{sy + offsets[2]}" font-size="{fonts[2]}" '
            f'fill="{MUTED_COLOR}">{html.escape(line3)}</text>'
        ),
    ]
    if line4:
        parts.append(
            f'<text x="56" y="{sy + offsets[3]}" font-size="{fonts[3]}" '
            f'fill="{MUTED_COLOR}">{html.escape(line4)}</text>',
        )

    if not show_bubble:
        return parts, None

    cx = mx(model["total_minutes"])
    cy = my(model["score_pct"])
    r = mr(model["total_output_tokens"])
    parts.append(
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{color}" '
        f'fill-opacity="0.72" stroke="{TEXT_COLOR}" stroke-width="1.5"/>',
    )
    short = compact_bubble_name(model["label"])
    detail = (
        f"{model['score_pct']:.1f}% · {model['total_minutes']:.1f}m · "
        f"{fmt_tokens(model['total_output_tokens'])}"
    )
    return parts, BubbleLabel(model["id"], cx, cy, r, short, detail)


def _frontier_legend(height: int) -> list[str]:
    """Build the single legend line under the model sidebar."""
    return [
        (
            f'<line x1="34" y1="{height - 34}" x2="48" y2="{height - 34}" '
            f'stroke="{MUTED_COLOR}" stroke-width="1.8" stroke-dasharray="4,3"/>'
        ),
        (
            f'<text x="56" y="{height - 30}" font-size="11" fill="{SUBTEXT_COLOR}">'
            f"Dashed = speed/quality frontier</text>"
        ),
    ]


def _outlier_banner(
    outliers: list[ModelRecord],
    px0: float,
    px1: float,
    py1: float,
) -> tuple[list[str], LabelBox]:
    """Build a small dark callout for runs that sit beyond the healthy x scale."""
    lines = [
        f"Off-scale outlier: {model['label']} — {model['score_pct']:.1f}% in "
        f"{model['total_minutes']:.1f}m"
        for model in outliers
    ]
    box_w = min(
        px1 - px0 - 16.0,
        max(_label_width(line, OUTLIER_BANNER_FONT) for line in lines) + 24.0,
    )
    box_h = len(lines) * OUTLIER_BANNER_LINE_H + 12
    x1 = px1 - 8.0
    x0 = max(px0 + 8.0, x1 - box_w)
    y0 = py1 - box_h - 8.0
    parts = [
        (
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{box_w:.1f}" '
            f'height="{box_h}" rx="6" fill="{SURFACE_BG}" stroke="{BORDER_COLOR}" '
            f'data-outlier-banner="1"/>'
        ),
    ]
    for idx, line in enumerate(lines):
        parts.append(
            f'<text x="{x0 + 12:.1f}" y="{y0 + 19 + idx * OUTLIER_BANNER_LINE_H:.1f}" '
            f'font-size="{OUTLIER_BANNER_FONT}" fill="{TEXT_COLOR}" '
            f'data-outlier-line="{idx}">{html.escape(line)}</text>',
        )
    return parts, (x0, y0, x0 + box_w, y0 + box_h)


def render_frontier_svg(data: BaselineSummary) -> str:
    """Render the Image-2 scatter with one bubble per model and a Pareto frontier."""
    models = data["models"]
    healthy, outliers = split_outliers(models)
    width = 1120
    compact = len(models) > COMPACT_MODEL_LIMIT
    dense = len(models) > DENSE_MODEL_LIMIT
    if dense:
        sidebar_step = DENSE_SIDEBAR_STEP
    elif compact:
        sidebar_step = COMPACT_SIDEBAR_STEP
    else:
        sidebar_step = FULL_SIDEBAR_STEP
    height = max(660, 120 + sidebar_step * len(models))
    left_w = 340
    px0, py0, px1, py1 = left_w + 78, 86, width - 48, height - 88
    pw, ph = px1 - px0, py1 - py0
    all_y = [model["score_pct"] for model in models]
    all_y.extend(
        ds["score_pct"]
        for model in models
        for ds in model.get("dimensions", {}).values()
    )
    headroom = HEALTHY_X_HEADROOM if outliers else DEFAULT_X_HEADROOM
    max_x = (
        max(
            [model["total_minutes"] for model in healthy] + [1.0],
        )
        * headroom
    )
    min_y = max(0.0, min([*all_y, 50.0]) - 8.0)
    min_y = math.floor(min_y / 10.0) * 10.0
    max_y = 100.0
    max_tok = max([model["total_output_tokens"] for model in models] + [1.0])

    def mx(val: float) -> float:
        return px0 + (val / max_x) * pw

    def my(val: float) -> float:
        return py1 - ((val - min_y) / max(1.0, max_y - min_y)) * ph

    def mr(tok: float) -> float:
        return 12.0 + 22.0 * math.sqrt(max(0.0, tok) / max_tok)

    subtitle_text = (
        "X: Total Suite Minutes  ·  Y: Score /100  ·  "
        "Bubble size: Total Output Tokens (incl. reasoning)  ·  Top-left = best"
    )
    if note := concurrency_note(models):
        subtitle_text += f"  ·  {note}"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="{CANVAS_BG}"/>',
        f"<style>text {{ font-family: {FONT}; fill: {TEXT_COLOR}; }}</style>",
        (
            f'<rect x="18" y="18" width="{left_w - 26}" height="{height - 36}" '
            f'rx="8" fill="{MANTLE_BG}" stroke="{BORDER_COLOR}"/>'
        ),
        (
            f'<text x="36" y="48" font-size="13" font-weight="700" fill="{SUBTEXT_COLOR}">'
            f"MODELS IN BASELINE</text>"
        ),
        (
            f'<text x="{px0}" y="44" font-size="15" font-weight="700" fill="{TEXT_COLOR}">'
            f"— SCATTER GRAPH · QUALITY VS DELIVERY TIME</text>"
        ),
        (
            f'<text x="{px0}" y="66" font-size="12.5" fill="{MUTED_COLOR}">'
            f"{html.escape(subtitle_text)}</text>"
        ),
    ]
    parts.extend(
        _frontier_axes(mx, my, px0, py0, px1, py1, min_y, max_y, max_x, height),
    )
    parts.extend(_pareto_polyline(healthy, mx, my))
    placed: list[LabelBox] = []
    if outliers:
        banner_parts, banner_box = _outlier_banner(outliers, px0, px1, py1)
        parts.extend(banner_parts)
        placed.append(banner_box)
    outlier_ids = {model["id"] for model in outliers}
    entries = [
        _frontier_model(
            model,
            idx,
            mx,
            my,
            mr,
            sidebar_step,
            compact,
            dense,
            model["id"] not in outlier_ids,
        )
        for idx, model in enumerate(models)
    ]
    # Reserve every drawn bubble before placing any label. A label then misses
    # all bubbles, including the ones drawn later in the model order.
    placed.extend(bubble_box(label) for _, label in entries if label is not None)
    for bubble_parts, label in entries:
        parts.extend(bubble_parts)
        if label is None:
            continue
        cand, box = _pick_label_slot(label, px0, py0, px1, py1, placed)
        placed.append(box)
        parts.extend(_label_parts(label, cand))
    parts.extend(_frontier_legend(height))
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
