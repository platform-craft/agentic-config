"""Tests for the baseline chart generator."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from render_charts import (
    main,
    render_frontier_svg,
    render_interactive_html,
    render_leaderboard_svg,
)

FRONTIER_WIDTH = 1120
FRONTIER_HEIGHT = 660
DIMENSION_RADIUS = "5.5"
CROWDED_MODEL_COUNT = 14
CROWDED_HEIGHT = 904  # max(660, 120 + 56 * 14)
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


class RenderFrontierSvgTest(unittest.TestCase):
    """The frontier SVG is dark, bounded, and safe for fourteen models."""

    def test_outputs_valid_svg_with_bounded_dots_and_pareto_line(self) -> None:
        """Dimension dots stay inside the viewport and a dashed frontier is drawn."""
        svg = render_frontier_svg(sample_data())
        self.assertEqual(svg.count("<svg "), 1)
        self.assertEqual(svg.count("</svg>"), 1)
        self.assertIn("http://www.w3.org/2000/svg", svg)
        dot_pattern = re.compile(
            rf'<circle cx="([\d.]+)" cy="([\d.]+)" r="{re.escape(DIMENSION_RADIUS)}"',
        )
        dots = dot_pattern.findall(svg)
        self.assertTrue(dots)
        for cx_text, cy_text in dots:
            cx = float(cx_text)
            cy = float(cy_text)
            self.assertGreaterEqual(cx, 0.0)
            self.assertLessEqual(cx, FRONTIER_WIDTH)
            self.assertGreaterEqual(cy, 0.0)
            self.assertLessEqual(cy, FRONTIER_HEIGHT)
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

    def test_fourteen_models_get_a_taller_compact_sidebar(self) -> None:
        """Fourteen models expand the canvas and use compact 56px sidebar rows."""
        svg = render_frontier_svg(crowded_data())
        self.assertIn(f'height="{CROWDED_HEIGHT}"', svg)
        sidebar_y = [
            float(value) for value in re.findall(r'<text x="56" y="([\d.]+)"', svg)
        ]
        expected = [70.0 + idx * 56 for idx in range(CROWDED_MODEL_COUNT)]
        self.assertTrue(set(expected).issubset(set(sidebar_y)))
        self.assertLessEqual(max(expected), CROWDED_HEIGHT - 80)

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
        for selector in ("x-axis", "y-axis", "size-axis", "show-dims"):
            self.assertIn(f'id="{selector}"', page)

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


class MainSvgOnlyTest(unittest.TestCase):
    """The svg-only mode writes the three vector outputs without rsvg-convert."""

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


if __name__ == "__main__":
    unittest.main()
