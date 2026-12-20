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


class RenderLeaderboardSvgTest(unittest.TestCase):
    """The leaderboard SVG is well formed and carries labels, scores, and n/a cells."""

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
        """A summary with agentic fields renders the new columns and their values."""
        svg = render_leaderboard_svg(agentic_data())
        self.assertIn('width="1520"', svg)
        self.assertNotIn('width="1280"', svg)
        for header in ("judge", "auto", "comp", "patch", "turns", "cost $"):
            self.assertIn(header, svg)
        self.assertIn("0.76", svg)
        self.assertIn("0.42", svg)
        self.assertIn("12.5", svg)


class RenderFrontierSvgTest(unittest.TestCase):
    """The frontier SVG is well formed with in-bounds dots and a Pareto polyline."""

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


class RenderInteractiveHtmlTest(unittest.TestCase):
    """The interactive HTML embeds the data payload and exposes the selectors."""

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
