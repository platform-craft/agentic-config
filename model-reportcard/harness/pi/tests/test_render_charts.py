"""Tests for the baseline chart generator."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from render_charts import (
    KIND_COLORS,
    main,
    render_frontier_svg,
    render_interactive_html,
    render_leaderboard_svg,
    split_outliers,
)

FRONTIER_WIDTH = 1120
FRONTIER_HEIGHT = 660
CROWDED_MODEL_COUNT = 14
CROWDED_HEIGHT = 708  # max(660, 120 + 42 * 14)
DENSE_MODEL_COUNT = 17
DENSE_HEIGHT = 834  # max(660, 120 + 42 * 17)
PLOT_X0 = 418  # left_w 340 + 78
PLOT_X1 = 1072  # width 1120 - 48

MOCHA_TOKYO_ACCENTS = (
    "#7AA2F7",
    "#94E2D5",
    "#A6E3A1",
    "#CBA6F7",
    "#FAB387",
    "#F38BA8",
    "#F9E2AF",
    "#74C7EC",
    "#F5C2E7",
    "#B4BEFE",
    "#89DCEB",
    "#EBA0AC",
    "#BB9AF7",
    "#7DCFFF",
)


def make_model(**overrides: object) -> dict[str, object]:
    """Return a complete baseline model record with optional field overrides."""
    model: dict[str, object] = {
        "id": "api",
        "label": "Qwen4-35B-A3B · OpenRouter (API)",
        "sublabel": "API control · unbounded thinking",
        "kind": "api",
        "score_pct": 80.9,
        "mean_checks": 3.24,
        "pass_count": 11,
        "pass_pct": 64.7,
        "graded_count": 17,
        "total_tasks": 18,
        "cap_or_err_count": 2,
        "total_minutes": 10.76,
        "min_per_task": 0.6,
        "median_task_s": 22.8,
        "total_output_tokens": 174355,
        "avg_output_tokens": 9686.4,
        "total_reasoning_tokens": 153438,
        "reasoning_pct": 88.0,
        "eff_tok_s": 272.6,
        "avg_ttft_ms": 265.7,
        "total_turns": 54,
        "wh": None,
        "task_scores_01": [0.25, 0.5, 0.75, 1.0],
        "dimensions": {
            "one-off": {
                "score_pct": 75.0,
                "pass_count": 3,
                "graded_count": 4,
                "minutes": 2.1,
                "output_tokens": 30000,
            },
        },
        "tasks": {},
    }
    model.update(overrides)
    return model


def sample_data() -> dict[str, object]:
    """Return a two-model baseline summary with one API and one local model."""
    return {
        "title": "Qwen4-35B-A3B Control Baseline",
        "subtitle": "17 graded tasks · Pi validation",
        "footnote": "Blind judge: single pass over randomized packets.",
        "models": [
            make_model(),
            make_model(
                id="basalt",
                label="Qwen4-35B-A3B · Basalt NVFP4",
                sublabel="local · NVFP4",
                kind="local-basalt",
                score_pct=70.5,
                pass_count=9,
                total_minutes=5.0,
                total_output_tokens=120000,
                wh=18.4,
                task_scores_01=[0.0, 0.5, 1.0, 1.0],
                dimensions={
                    "one-off": {
                        "score_pct": 60.0,
                        "pass_count": 2,
                        "graded_count": 4,
                        "minutes": 4.0,
                        "output_tokens": 20000,
                    },
                },
            ),
        ],
    }


def agentic_data() -> dict[str, object]:
    """Return a baseline summary carrying the new agentic telemetry fields."""
    first = make_model(
        auto_score_pct=76.0,
        not_compiling=1,
        no_patch=0,
        avg_turns=12.5,
        cost_usd=0.42,
        tool_errors=2,
    )
    second = make_model(
        id="basalt",
        label="Qwen4-35B-A3B · Basalt NVFP4",
        sublabel="local · NVFP4",
        kind="local-basalt",
        score_pct=70.5,
        pass_count=9,
        total_minutes=5.0,
        total_output_tokens=120000,
        wh=18.4,
        task_scores_01=[0.0, 0.5, 1.0, 1.0],
        auto_score_pct=None,
        not_compiling=0,
        no_patch=1,
        avg_turns=9.0,
        cost_usd=None,
        tool_errors=0,
    )
    return {
        "title": "Qwen4-35B-A3B Control Baseline",
        "subtitle": "17 graded tasks · Pi validation",
        "footnote": "Blind judge: single pass over randomized packets.",
        "models": [first, second],
    }


def crowded_data(count: int = CROWDED_MODEL_COUNT) -> dict[str, object]:
    """Return many models bunched together so bubble labels must be staggered."""
    kinds = ("api", "local-basalt", "local-strata", "local-radiance")
    models = [
        make_model(
            id=f"model-{idx:02d}",
            label=f"Qwen4-35B-A3B · Model {idx:02d}",
            kind=kinds[idx % len(kinds)],
            score_pct=80.0 + (idx % 7) * 1.5,
            total_minutes=10.0 + (idx % 5) * 0.4,
            total_output_tokens=150000 + idx * 2000,
            avg_output_tokens=9000 + idx * 100,
            dimensions={},
        )
        for idx in range(count)
    ]
    return {
        "title": "Qwen4-35B-A3B Crowded Baseline",
        "subtitle": "14 models · Pi validation",
        "footnote": "Blind judge: single pass over randomized packets.",
        "models": models,
    }


def fleet_data() -> dict[str, object]:
    """Return a 17-model fleet with one run far beyond the healthy time range."""
    labels = (
        "Ernie 5.5 Flash · OpenRouter",
        "DeepSeek V4.1 Flash · OpenRouter",
        "GLM-5.3 Flash · OpenRouter",
        "HY4 Flash · OpenRouter",
        "Muse Glimmer 30B · OpenRouter",
        "Qwen4-35B-A3B · OpenRouter",
        "Qwen3.8-27B · OpenRouter",
        "Qwen3.8 Flash · OpenRouter",
        "HY4 Flash IQR · Radiance TP4",
        "Qwen3.8-27B · Radiance TP1",
        "DeepSeek V4.1 Flash · Radiance TP4",
        "Qwen3.8 Flash Next 1M · Radiance TP4",
        "Ernie 5.5 Flash · Radiance TP4",
        "Muse Glimmer 30B · Radiance TP1",
        "Qwen4-35B-A3B · Strata Q4_K_M",
        "Qwen4-35B-A3B · Basalt NVFP4",
    )
    models = [
        make_model(
            id=f"fleet-{idx:02d}",
            label=label,
            kind="local-radiance" if idx % 2 == 0 else "api",
            score_pct=45.0 + idx * 2.0,
            total_minutes=3.0 + idx * 2.5,
            total_output_tokens=100_000 + idx * 5_000,
            avg_output_tokens=6_000 + idx * 200,
            dimensions={},
        )
        for idx, label in enumerate(labels)
    ]
    models.append(
        make_model(
            id="oom-run",
            label="GLM-5.3 Flash · Radiance TP4 (OOM)",
            sublabel="4x R9700 · OOM after task 1",
            kind="local-radiance",
            score_pct=25.0,
            total_minutes=206.78,
            total_output_tokens=35_712,
            avg_output_tokens=595,
            dimensions={},
        ),
    )
    return {
        "title": "Fleet Benchmark",
        "subtitle": "17 completed models · Pi validation",
        "footnote": "Blind judge: single pass over randomized packets.",
        "models": models,
    }


def effort_data() -> dict[str, object]:
    """Return a summary with two distinct effort tiers."""
    data = sample_data()
    data["models"][0]["effort"] = "high"
    data["models"][1]["effort"] = "default"
    return data


def label_boxes(svg: str) -> dict[str, tuple[float, float, float, float]]:
    """Recover each bubble label's combined two-line box from rendered SVG text.

    Width factors match the renderer's DejaVu Sans estimate: 0.60 bold and
    0.55 regular. The boxes are computed from the output, not from placement state.
    """
    pattern = re.compile(
        r'<text x="([\d.]+)" y="([\d.]+)" font-size="([\d.]+)" '
        r'(font-weight="700" |fill="[^"]+" )?text-anchor="(middle|start|end)" '
        r'data-label-id="([^"]+)">([^<]*)</text>',
    )
    boxes: dict[str, tuple[float, float, float, float]] = {}
    for x_text, y_text, size_text, weight, anchor, model_id, text in pattern.findall(
        svg,
    ):
        x, y, size = float(x_text), float(y_text), float(size_text)
        width = len(text) * size * (0.60 if weight == 'font-weight="700" ' else 0.55)
        if anchor == "middle":
            x0, x1 = x - width / 2, x + width / 2
        elif anchor == "end":
            x0, x1 = x - width, x
        else:
            x0, x1 = x, x + width
        box = (x0, y - 12, x1, y + 3)
        if model_id in boxes:
            prior = boxes[model_id]
            boxes[model_id] = (
                min(prior[0], box[0]),
                min(prior[1], box[1]),
                max(prior[2], box[2]),
                max(prior[3], box[3]),
            )
        else:
            boxes[model_id] = box
    return boxes


def bubble_boxes(svg: str) -> list[tuple[float, float, float, float]]:
    """Recover each drawn bubble's padded bounding box from the frontier SVG.

    The renderer reserves ``(cx - r - 4, cy - r - 4, cx + r + 4, cy + r + 4)``
    for every bubble, so the same margin is applied here.
    """
    pattern = re.compile(
        r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" fill="[^"]+" '
        r'fill-opacity="0.72" stroke="#CDD6F4" stroke-width="1.5"',
    )
    boxes: list[tuple[float, float, float, float]] = []
    for cx_text, cy_text, r_text in pattern.findall(svg):
        cx, cy, radius = float(cx_text), float(cy_text), float(r_text)
        boxes.append(
            (cx - radius - 4, cy - radius - 4, cx + radius + 4, cy + radius + 4),
        )
    return boxes


def boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    """Return whether two recovered boxes touch."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def legend_badges(svg: str) -> dict[str, str]:
    """Recover each category badge label and its fill color from the leaderboard."""
    pattern = re.compile(
        r'<circle cx="[\d.]+" cy="[\d.]+" r="6" fill="(#[0-9A-Fa-f]{6})"/>\s*'
        r'<text x="[\d.]+" y="[\d.]+" font-size="13" font-weight="600" '
        r'fill="[^"]+">([^<]+)</text>',
    )
    return {label: color for color, label in pattern.findall(svg)}


def top_cluster_data(count: int = 12) -> dict[str, object]:
    """Return a fleet whose bubbles all sit in the 97 to 100 percent band."""
    models = [
        make_model(
            id=f"top-{idx:02d}",
            label=f"Top Model {idx:02d} · OpenRouter",
            kind="api",
            score_pct=97.0 + (idx % 4),
            total_minutes=5.0 + idx * 1.5,
            total_output_tokens=100_000 + idx * 4_000,
            avg_output_tokens=5_000 + idx * 100,
            dimensions={},
        )
        for idx in range(count)
    ]
    return {
        "title": "Top Cluster Baseline",
        "subtitle": f"{count} models near the score ceiling",
        "footnote": "Blind judge: single pass over randomized packets.",
        "models": models,
    }


def concurrency_data() -> dict[str, object]:
    """Return a summary with two concurrency levels and batch telemetry."""
    data = sample_data()
    data["models"][0]["concurrency"] = 1
    data["models"][0]["batch_minutes"] = 42.5
    data["models"][0]["avg_iters"] = 3.5
    data["models"][1]["concurrency"] = 4
    data["models"][1]["batch_minutes"] = 12.0
    data["models"][1]["avg_iters"] = 2.0
    return data


class RenderLeaderboardSvgTest(unittest.TestCase):
    """The leaderboard SVG uses the dark palette and carries the reqs column."""

    def test_outputs_valid_svg_with_labels_scores_and_na(self) -> None:
        """The leaderboard renders model labels, score columns, and n/a for missing Wh."""
        svg = render_leaderboard_svg(sample_data())
        self.assertEqual(svg.count("<svg "), 1)
        self.assertEqual(svg.count("</svg>"), 1)
        self.assertEqual(svg.count("<style>"), 1)
        self.assertEqual(svg.count("</style>"), 1)
        self.assertTrue(svg.startswith("<svg "))
        self.assertTrue(svg.endswith("</svg>"))
        self.assertIn("http://www.w3.org/2000/svg", svg)
        self.assertIn("Qwen4-35B-A3B · OpenRouter (API)", svg)
        self.assertIn("Qwen4-35B-A3B · Basalt NVFP4", svg)
        self.assertIn("score", svg)
        self.assertIn("judge", svg)
        self.assertIn("0.81", svg)
        self.assertIn("n/a", svg)
        self.assertIn("18.4", svg)

    def test_legacy_summary_keeps_legacy_columns_and_width(self) -> None:
        """A summary without agentic fields keeps the original eight-column layout."""
        svg = render_leaderboard_svg(sample_data())
        self.assertIn('width="1280"', svg)
        self.assertNotIn('width="1520"', svg)
        self.assertNotIn(">auto<", svg)
        self.assertNotIn(">not<", svg)
        self.assertNotIn(">cost $<", svg)

    def test_agentic_summary_adds_columns_and_values(self) -> None:
        """A summary with agentic fields renders reqs, not turns, and their values."""
        svg = render_leaderboard_svg(agentic_data())
        self.assertIn('width="1520"', svg)
        self.assertNotIn('width="1280"', svg)
        for header in ("judge", "auto", "comp", "patch", "reqs", "cost $"):
            self.assertIn(f">{header}<", svg)
        self.assertNotIn(">turns<", svg)
        self.assertIn("0.76", svg)
        self.assertIn("0.42", svg)
        self.assertIn("12.5", svg)

    def test_dark_palette_and_row_surfaces(self) -> None:
        """Canvas, text, highlight row, and gridlines use the dark palette."""
        svg = render_leaderboard_svg(agentic_data())
        self.assertIn('fill="#1E1E2E"', svg)
        self.assertIn("fill: #CDD6F4", svg)
        self.assertIn('fill="#A6ADC8"', svg)
        self.assertIn('fill="#7F849C"', svg)
        self.assertIn('fill="#1F2B46"', svg)
        self.assertIn('fill="#24273A"', svg)
        self.assertIn('stroke="#313244"', svg)
        for color in ("#7AA2F7", "#B4BEFE", "#FAB387", "#F9E2AF"):
            self.assertIn(color, svg)

    def test_avg_requests_key_is_accepted(self) -> None:
        """The reqs cell and sidebar bit accept avg_requests when avg_turns is absent."""
        model = make_model()
        model["auto_score_pct"] = 76.0  # trigger the agentic layout
        model["avg_requests"] = 7.5  # avg_turns is absent on this record
        data = {
            "title": "Requests Baseline",
            "subtitle": "inner requests",
            "footnote": "note",
            "models": [model],
        }
        svg = render_leaderboard_svg(data)
        self.assertIn(">reqs<", svg)
        self.assertIn(">7.5<", svg)
        frontier = render_frontier_svg(data)
        self.assertIn("Turns 7.5", frontier)


class KindLegendTest(unittest.TestCase):
    """Radiance deployment tiers carry distinct badges with a legacy fallback."""

    def test_tp4_and_split_badges_are_distinct(self) -> None:
        """The leaderboard shows two separate Radiance badges in two color pairs."""
        data = sample_data()
        data["models"].append(
            make_model(
                id="tp4",
                label="TP4 Model · Radiance TP4",
                kind="local-radiance-tp4",
            ),
        )
        data["models"].append(
            make_model(
                id="split",
                label="Split Model · Radiance TP1",
                kind="local-radiance-split",
            ),
        )
        badges = legend_badges(render_leaderboard_svg(data))
        self.assertEqual(badges["Radiance TP4"], "#94E2D5")
        self.assertEqual(badges["Radiance TP1/TP2"], "#CBA6F7")
        self.assertEqual(badges["API control"], "#7AA2F7")
        self.assertEqual(badges["Basalt"], "#FAB387")
        self.assertEqual(
            KIND_COLORS["local-radiance-tp4"],
            ("#94E2D5", "#A6E3A1"),
        )
        self.assertEqual(
            KIND_COLORS["local-radiance-split"],
            ("#CBA6F7", "#F5C2E7"),
        )

    def test_legacy_radiance_kind_maps_onto_the_tp4_badge(self) -> None:
        """An older summary still renders with the original teal TP4 pair."""
        self.assertEqual(
            KIND_COLORS["local-radiance"],
            KIND_COLORS["local-radiance-tp4"],
        )
        data = sample_data()
        data["models"][1]["kind"] = "local-radiance"
        badges = legend_badges(render_leaderboard_svg(data))
        self.assertEqual(badges["Radiance TP4"], "#94E2D5")


class RenderFrontierSvgTest(unittest.TestCase):
    """The frontier SVG is dark, bounded, and safe for large fleets."""

    def test_outputs_valid_svg_with_one_bubble_per_model_and_pareto_line(self) -> None:
        """One bubble per model replaces the old per-dimension sub-dots."""
        svg = render_frontier_svg(sample_data())
        self.assertEqual(svg.count("<svg "), 1)
        self.assertEqual(svg.count("</svg>"), 1)
        self.assertIn("http://www.w3.org/2000/svg", svg)
        self.assertNotIn('r="5.5"', svg)
        self.assertNotIn("Small dots = per-dimension subtotals", svg)
        bubble_pattern = re.compile(
            r'<circle cx="[\d.]+" cy="[\d.]+" r="[\d.]+" fill="[^"]+" '
            r'fill-opacity="0.72"',
        )
        self.assertEqual(len(bubble_pattern.findall(svg)), 2)
        polylines = re.findall(r'<polyline points="([^"]+)"', svg)
        self.assertEqual(len(polylines), 1)
        self.assertIn(" ", polylines[0])

    def test_agentic_fields_appear_in_static_sidebar(self) -> None:
        """The static frontier sidebar lists agentic telemetry when present."""
        svg = render_frontier_svg(agentic_data())
        self.assertIn("Auto 76.0%", svg)
        self.assertIn("Not comp 1", svg)
        self.assertIn("No patch 1", svg)
        self.assertIn("Turns 12.5", svg)
        self.assertIn("Cost $0.42", svg)
        self.assertIn("Tool err 2", svg)

    def test_dark_palette_bubble_rim_and_frontier(self) -> None:
        """The scatter canvas, sidebar, bubble rims, and frontier use dark colors."""
        svg = render_frontier_svg(sample_data())
        self.assertIn('fill="#1E1E2E"', svg)
        self.assertIn("fill: #CDD6F4", svg)
        self.assertIn('fill="#181825"', svg)
        self.assertIn('stroke="#313244"', svg)
        self.assertIn('stroke="#585B70"', svg)
        self.assertIn('stroke="#CDD6F4" stroke-width="1.5"', svg)
        self.assertIn('stroke="#7F849C" stroke-width="1.8" stroke-dasharray="6,5"', svg)

    def test_small_model_set_keeps_660_height_and_74_step(self) -> None:
        """Six or fewer models keep the original height and roomy 74px sidebar rows."""
        svg = render_frontier_svg(sample_data())
        self.assertIn(f'height="{FRONTIER_HEIGHT}"', svg)
        sidebar_y = [
            float(value) for value in re.findall(r'<text x="56" y="([\d.]+)"', svg)
        ]
        self.assertIn(78.0, sidebar_y)
        self.assertIn(152.0, sidebar_y)

    def test_fourteen_models_get_a_dense_sidebar(self) -> None:
        """More than ten models expand the canvas and use 42px sidebar rows."""
        svg = render_frontier_svg(crowded_data())
        self.assertIn(f'height="{CROWDED_HEIGHT}"', svg)
        sidebar_y = [
            float(value) for value in re.findall(r'<text x="56" y="([\d.]+)"', svg)
        ]
        expected = [60.0 + idx * 42 for idx in range(CROWDED_MODEL_COUNT)]
        self.assertTrue(set(expected).issubset(set(sidebar_y)))
        self.assertLessEqual(max(expected), CROWDED_HEIGHT - 80)

    def test_seventeen_models_get_a_dense_sidebar(self) -> None:
        """Seventeen models keep every sidebar row inside the taller canvas."""
        svg = render_frontier_svg(crowded_data(DENSE_MODEL_COUNT))
        self.assertIn(f'height="{DENSE_HEIGHT}"', svg)
        sidebar_y = [
            float(value) for value in re.findall(r'<text x="56" y="([\d.]+)"', svg)
        ]
        expected = [60.0 + idx * 42 for idx in range(DENSE_MODEL_COUNT)]
        self.assertTrue(set(expected).issubset(set(sidebar_y)))
        self.assertLessEqual(max(expected), DENSE_HEIGHT - 80)

    def test_fourteen_model_labels_stay_in_plot_and_do_not_overlap(self) -> None:
        """Every crowded label stays in the plot and misses every other label."""
        svg = render_frontier_svg(crowded_data())
        boxes = label_boxes(svg)
        self.assertEqual(len(boxes), CROWDED_MODEL_COUNT)
        for x0, y0, x1, y1 in boxes.values():
            self.assertGreaterEqual(x0, PLOT_X0)
            self.assertLessEqual(x1, PLOT_X1)
            self.assertGreaterEqual(y0, 86)
            self.assertLessEqual(y1, CROWDED_HEIGHT - 88)
        placed = list(boxes.items())
        for idx in range(len(placed)):
            for jdx in range(idx + 1, len(placed)):
                a = placed[idx][1]
                b = placed[jdx][1]
                self.assertFalse(
                    a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3],
                    f"{placed[idx][0]} overlaps {placed[jdx][0]}",
                )

    def test_seventeen_model_labels_stay_in_plot_and_do_not_overlap(self) -> None:
        """Seventeen labels use collision-free slots inside the larger plot."""
        svg = render_frontier_svg(crowded_data(DENSE_MODEL_COUNT))
        boxes = label_boxes(svg)
        self.assertEqual(len(boxes), DENSE_MODEL_COUNT)
        for x0, y0, x1, y1 in boxes.values():
            self.assertGreaterEqual(x0, PLOT_X0)
            self.assertLessEqual(x1, PLOT_X1)
            self.assertGreaterEqual(y0, 86)
            self.assertLessEqual(y1, DENSE_HEIGHT - 88)
        placed = list(boxes.items())
        for idx in range(len(placed)):
            for jdx in range(idx + 1, len(placed)):
                a = placed[idx][1]
                b = placed[jdx][1]
                self.assertFalse(
                    a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3],
                    f"{placed[idx][0]} overlaps {placed[jdx][0]}",
                )

    def test_staggered_labels_draw_subtle_connectors(self) -> None:
        """Crowded labels use staggered slots with light connectors to their bubbles."""
        svg = render_frontier_svg(crowded_data())
        connectors = re.findall(r'data-connector="([^"]+)"', svg)
        self.assertTrue(connectors)
        self.assertIn('stroke="#585B70" stroke-width="1" data-connector=', svg)

    def test_fourteen_model_palette_is_distinct(self) -> None:
        """Fourteen models exercise every distinct bright palette color."""
        svg = render_frontier_svg(crowded_data())
        for color in MOCHA_TOKYO_ACCENTS:
            self.assertIn(color, svg)


class OutlierBannerTest(unittest.TestCase):
    """A stalled run gets a callout instead of flattening the healthy x axis."""

    def test_split_outliers_flags_only_the_stalled_run(self) -> None:
        """The healthy set keeps sixteen runs and the OOM run stands apart."""
        data = fleet_data()
        healthy, outliers = split_outliers(data["models"])
        self.assertEqual(len(healthy), 16)
        self.assertEqual([model["id"] for model in outliers], ["oom-run"])

    def test_outlier_stays_in_sidebar_and_gets_a_callout(self) -> None:
        """The sidebar and banner name the outlier, while the plot drops its bubble."""
        svg = render_frontier_svg(fleet_data())
        self.assertIn('data-outlier-banner="1"', svg)
        self.assertIn("Off-scale outlier: GLM-5.3 Flash · Radiance TP4 (OOM)", svg)
        self.assertIn("25.0% in 206.8m", svg)
        self.assertIn("GLM-5.3 Flash · Radiance TP4 (OOM)", svg)
        self.assertNotIn('data-label-id="oom-run"', svg)
        bubble_pattern = re.compile(
            r'<circle cx="[\d.]+" cy="[\d.]+" r="[\d.]+" fill="[^"]+" '
            r'fill-opacity="0.72"',
        )
        self.assertEqual(len(bubble_pattern.findall(svg)), 16)

    def test_bubble_names_are_compact_and_unique(self) -> None:
        """Each plotted bubble carries a short name that identifies its model."""
        svg = render_frontier_svg(fleet_data())
        names = re.findall(
            r'font-size="12\.5" font-weight="700"[^>]*data-label-id="[^"]+">'
            r"([^<]*)</text>",
            svg,
        )
        self.assertEqual(len(names), 16)
        self.assertEqual(len(set(names)), 16)
        self.assertIn("Ernie 5.5 Flash · OR", names)
        self.assertIn("Qwen4-35B · Strata", names)
        self.assertIn("Qwen4-35B · Basalt", names)

    def test_healthy_x_axis_ignores_outlier_time(self) -> None:
        """The x ticks stop near the healthy maximum, not the stalled run."""
        svg = render_frontier_svg(fleet_data())
        ticks = [
            float(value)
            for value in re.findall(r'text-anchor="middle">([\d.]+)m</text>', svg)
        ]
        self.assertTrue(ticks)
        self.assertLessEqual(max(ticks), 50.0)

    def test_banner_does_not_take_a_bubble_label_slot(self) -> None:
        """The callout reserves plot space before labels choose their slots."""
        svg = render_frontier_svg(fleet_data())
        match = re.search(
            r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"'
            r'[^>]*data-outlier-banner="1"',
            svg,
        )
        self.assertIsNotNone(match)
        x0, y0, width, height = (float(value) for value in match.groups())
        banner = (x0, y0, x0 + width, y0 + height)
        for model_id, box in label_boxes(svg).items():
            self.assertFalse(
                box[0] < banner[2]
                and banner[0] < box[2]
                and box[1] < banner[3]
                and banner[1] < box[3],
                f"{model_id} overlaps the outlier banner",
            )


class BubbleCollisionTest(unittest.TestCase):
    """Labels never cover a drawn bubble, even at the score ceiling."""

    def test_top_cluster_labels_clear_every_bubble_box(self) -> None:
        """Twelve bubbles at 97 to 100 percent leave every label box clear."""
        svg = render_frontier_svg(top_cluster_data())
        labels = label_boxes(svg)
        bubbles = bubble_boxes(svg)
        self.assertEqual(len(bubbles), 12)
        self.assertEqual(len(labels), 12)
        for model_id, box in labels.items():
            for idx, bubble in enumerate(bubbles):
                self.assertFalse(
                    boxes_overlap(box, bubble),
                    f"{model_id} label overlaps bubble {idx}",
                )

    def test_top_cluster_labels_stagger_below_the_bubble_band(self) -> None:
        """Collision avoidance moves crowded labels down with connector lines."""
        svg = render_frontier_svg(top_cluster_data())
        connectors = re.findall(r'data-connector="([^"]+)"', svg)
        self.assertGreaterEqual(len(connectors), 10)
        self.assertIn('stroke="#585B70" stroke-width="1" data-connector=', svg)
        label_tops = [box[1] for box in label_boxes(svg).values()]
        bubble_bottoms = [box[3] for box in bubble_boxes(svg)]
        self.assertGreater(min(label_tops), min(bubble_bottoms) - 4)


class RenderInteractiveHtmlTest(unittest.TestCase):
    """The interactive HTML is themed dark and embeds the data payload."""

    def test_embeds_payload_and_selectors(self) -> None:
        """The data payload, model checkboxes, and X/Y/size selectors are present."""
        page = render_interactive_html(sample_data())
        self.assertIn("const DATA = ", page)
        self.assertIn("Qwen4-35B-A3B Control Baseline", page)
        self.assertIn("basalt", page)
        self.assertIn('id="model-list"', page)
        self.assertIn('type="checkbox"', page)
        for selector in ("effort-filter", "x-axis", "y-axis", "size-axis", "show-dims"):
            self.assertIn(f'id="{selector}"', page)

    def test_effort_filter_lists_each_tier(self) -> None:
        """The interactive page offers all efforts and one option per tier."""
        page = render_interactive_html(effort_data())
        self.assertIn('<option value="all" selected>All efforts</option>', page)
        self.assertIn('<option value="high">high</option>', page)
        self.assertIn('<option value="default">default</option>', page)
        self.assertIn('effort === "all"', page)
        self.assertIn('"effort-filter"', page)

    def test_agentic_axis_options_and_details(self) -> None:
        """Agentic axis options and detail lines are present when data carries them."""
        page = render_interactive_html(agentic_data())
        for option in (
            'value="auto_score_pct"',
            'value="avg_turns"',
            'value="cost_usd"',
        ):
            self.assertIn(option, page)
        self.assertIn("Auto Score (%)", page)
        self.assertIn("Avg Turns", page)
        self.assertIn("Cost ($)", page)
        self.assertIn("function agenticLines(m)", page)
        self.assertIn("Auto:", page)
        self.assertIn("Not comp:", page)
        self.assertIn("No patch:", page)
        self.assertIn("Tool err:", page)

    def test_dark_theme_surfaces(self) -> None:
        """Body, sidebar, chart, table, tooltip, and API rows use dark colors."""
        page = render_interactive_html(agentic_data())
        self.assertIn("background: #1E1E2E", page)
        self.assertIn("background: #181825", page)
        self.assertIn("border: 1px solid #313244", page)
        self.assertIn("tr.api-row { background: #1F2B46; }", page)
        self.assertIn('stroke="#585B70"', page)
        self.assertIn('stroke="#CDD6F4"', page)
        self.assertIn('stroke="#313244"', page)
        self.assertIn("function axisValue(m, key)", page)


class ConcurrencySupportTest(unittest.TestCase):
    """Batch concurrency is filterable, split into charts, and shown in details."""

    def test_html_offers_batch_axis_and_concurrency_filter(self) -> None:
        """The interactive page exposes batch minutes and one c=N option per tier."""
        page = render_interactive_html(concurrency_data())
        self.assertIn('<option value="batch_minutes">Batch Minutes</option>', page)
        self.assertIn('id="concurrency-filter"', page)
        self.assertIn('<option value="all" selected>All concurrency</option>', page)
        self.assertIn('<option value="1">c=1</option>', page)
        self.assertIn('<option value="4">c=4</option>', page)
        self.assertIn("c=${m.concurrency}", page)
        self.assertIn("Iters:", page)
        self.assertIn("Concurrency: c=1, c=4", page)
        self.assertIn("concurrency-filter", page.split('addEventListener("change"')[0])

    def test_static_sidebar_and_subtitle_show_batch_telemetry(self) -> None:
        """The static frontier lists c=N and iters in its sidebar and subtitle."""
        svg = render_frontier_svg(concurrency_data())
        self.assertIn("Concurrency: c=1, c=4", svg)
        self.assertIn("c=1", svg)
        self.assertIn("c=4", svg)
        self.assertIn("Iters 3.5", svg)
        self.assertIn("Batch 42.5m", svg)

    def test_main_writes_one_chart_pair_per_concurrency_level(self) -> None:
        """Two concurrency levels produce two extra SVG pairs and PNG pairs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.json"
            summary.write_text(json.dumps(concurrency_data()), encoding="utf-8")
            rsvg = root / "fake-rsvg"
            write_fake_rsvg(rsvg)
            out_dir = root / "charts"
            code = main([str(summary), str(out_dir), "--rsvg-bin", str(rsvg)])
            self.assertEqual(code, 0)
            for name in (
                "leaderboard-c1.svg",
                "frontier-c1.svg",
                "leaderboard-c4.svg",
                "frontier-c4.svg",
                "leaderboard-c1.png",
                "frontier-c1.png",
                "leaderboard-c4.png",
                "frontier-c4.png",
            ):
                self.assertTrue((out_dir / name).is_file(), name)


def write_fake_rsvg(path: Path) -> None:
    """Write a tiny rsvg stand-in that copies a marker into each requested PNG."""
    script = (
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "out = Path(args[args.index('-o') + 1])\n"
        "out.write_bytes(b'PNG')\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o700)


class MainOutputTest(unittest.TestCase):
    """The chart generator writes combined and per-effort outputs."""

    def test_writes_svg_and_html_without_rsvg(self) -> None:
        """A temp directory receives leaderboard.svg, frontier.svg, and frontier.html."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.json"
            summary.write_text(json.dumps(sample_data()), encoding="utf-8")
            out_dir = root / "charts"
            code = main([str(summary), str(out_dir), "--svg-only"])
            self.assertEqual(code, 0)
            for name in ("leaderboard.svg", "frontier.svg", "frontier.html"):
                self.assertTrue((out_dir / name).is_file(), name)
            for name in ("leaderboard.png", "frontier.png"):
                self.assertFalse((out_dir / name).exists(), name)
            self.assertFalse((out_dir / "leaderboard-high.svg").exists())

    def test_svg_only_writes_effort_tier_files(self) -> None:
        """Two effort tiers get one SVG pair each beside the combined pair."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.json"
            summary.write_text(json.dumps(effort_data()), encoding="utf-8")
            out_dir = root / "charts"
            code = main([str(summary), str(out_dir), "--svg-only"])
            self.assertEqual(code, 0)
            for name in (
                "leaderboard.svg",
                "frontier.svg",
                "frontier.html",
                "leaderboard-high.svg",
                "frontier-high.svg",
                "leaderboard-default.svg",
                "frontier-default.svg",
            ):
                self.assertTrue((out_dir / name).is_file(), name)

    def test_effort_tiers_get_png_files(self) -> None:
        """Each effort pair gets matching PNG files when rsvg-convert is available."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.json"
            summary.write_text(json.dumps(effort_data()), encoding="utf-8")
            rsvg = root / "fake-rsvg"
            write_fake_rsvg(rsvg)
            out_dir = root / "charts"
            code = main([str(summary), str(out_dir), "--rsvg-bin", str(rsvg)])
            self.assertEqual(code, 0)
            for name in (
                "leaderboard.png",
                "frontier.png",
                "leaderboard-high.png",
                "frontier-high.png",
                "leaderboard-default.png",
                "frontier-default.png",
            ):
                self.assertTrue((out_dir / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
