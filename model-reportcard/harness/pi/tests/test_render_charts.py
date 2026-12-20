"""Tests for the baseline chart generator."""

import json
import math
import re
import tempfile
import unittest
from pathlib import Path

from render_charts import (
    KIND_COLORS,
    main,
    render_categories_svg,
    render_frontier_svg,
    render_interactive_html,
    render_leaderboard_svg,
    render_log_scatter_svg,
)

SCATTER_WIDTH = 1720
SCATTER_HEIGHT = 820
CROWDED_MODEL_COUNT = 14
DENSE_MODEL_COUNT = 17
DENSE_SCATTER_HEIGHT = 1010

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
        """The reqs cell accepts avg_requests when avg_turns is absent."""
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


def scatter_bubbles(svg: str) -> list[tuple[str, int, float]]:
    """Recover bubble model ids, numbers, and radii from a rendered scatter."""
    pattern = re.compile(
        r'<circle cx="[\d.]+" cy="[\d.]+" r="([\d.]+)" fill="[^"]+" '
        r'[^>]*data-bubble-index="(\d+)" data-model-id="([^"]+)"/>',
    )
    return [
        (model_id, int(number), float(radius))
        for radius, number, model_id in pattern.findall(svg)
    ]


def scatter_value(svg: str, pattern: str) -> list[str]:
    """Return one captured value per match in a rendered scatter."""
    return re.findall(pattern, svg)


class RenderLogScatterSvgTest(unittest.TestCase):
    """The static chart uses two log-x panels and numbered bubbles."""

    def test_outputs_two_panels_with_one_bubble_pair_per_model(self) -> None:
        """Each model gets one numbered bubble in each of the two panels."""
        svg = render_frontier_svg(sample_data())
        self.assertEqual(svg.count("<svg "), 1)
        self.assertEqual(svg.count("</svg>"), 1)
        self.assertIn("http://www.w3.org/2000/svg", svg)
        self.assertIn(f'width="{SCATTER_WIDTH}"', svg)
        self.assertIn(f'height="{SCATTER_HEIGHT}"', svg)
        self.assertEqual(len(scatter_bubbles(svg)), 4)
        self.assertEqual(len(re.findall(r"data-panel-index=", svg)), 2)
        self.assertIn("PANEL 1 — QUALITY VS DELIVERY TIME", svg)
        self.assertIn("PANEL 2 — QUALITY VS OUTPUT TOKENS", svg)

    def test_log_ticks_use_powers_of_ten(self) -> None:
        """Every x tick is a power of ten on both log axes."""
        svg = render_log_scatter_svg(fleet_data())
        ticks = [int(value) for value in re.findall(r'data-log-tick="(\d+)"', svg)]
        self.assertGreater(len(ticks), 4)
        for tick in ticks:
            self.assertEqual(tick, 10 ** round(math.log10(tick)))

    def test_wide_range_keeps_every_model_in_the_plot(self) -> None:
        """A slow run stays on the log axis instead of moving to a callout."""
        svg = render_frontier_svg(fleet_data())
        bubbles = scatter_bubbles(svg)
        self.assertEqual(len(bubbles), 34)
        self.assertEqual(len({model_id for model_id, _, _ in bubbles}), 17)
        self.assertIn("oom-run", {model_id for model_id, _, _ in bubbles})
        self.assertNotIn("data-outlier-banner", svg)

    def test_numbered_legend_matches_bubbles_and_palette(self) -> None:
        """The two-column key repeats each bubble number with its model color."""
        svg = render_frontier_svg(crowded_data())
        bubble_numbers = {number for _, number, _ in scatter_bubbles(svg)}
        legend_numbers = {
            int(value) for value in re.findall(r'data-legend-number="(\d+)"', svg)
        }
        expected = set(range(1, CROWDED_MODEL_COUNT + 1))
        self.assertEqual(bubble_numbers, expected)
        self.assertEqual(legend_numbers, expected)
        self.assertEqual(
            len(re.findall(r'data-legend-id="', svg)),
            CROWDED_MODEL_COUNT,
        )
        for color in MOCHA_TOKYO_ACCENTS:
            self.assertIn(color, svg)

    def test_dense_fleet_keeps_the_legend_inside_the_canvas(self) -> None:
        """Seventeen legend rows fit above the footer of a taller canvas."""
        svg = render_frontier_svg(crowded_data(DENSE_MODEL_COUNT))
        height_match = re.search(r'<svg[^>]*height="(\d+)"', svg)
        self.assertIsNotNone(height_match)
        height = int(height_match.group(1)) if height_match else 0
        self.assertGreaterEqual(height, DENSE_SCATTER_HEIGHT)
        legend_y = [
            float(value)
            for value in re.findall(
                r'<text x="[\d.]+" y="([\d.]+)" font-size="10"[^>]*'
                r"data-legend-number=",
                svg,
            )
        ]
        self.assertEqual(len(legend_y), DENSE_MODEL_COUNT)
        self.assertLess(max(legend_y), height - 50)

    def test_bubble_size_tracks_output_tokens(self) -> None:
        """Numbered bubbles scale between the configured radius bounds."""
        svg = render_frontier_svg(sample_data())
        radii = [radius for _, _, radius in scatter_bubbles(svg)]
        self.assertEqual(len(radii), 4)
        for radius in radii:
            self.assertGreaterEqual(radius, 11.0)
            self.assertLessEqual(radius, 24.0)
        self.assertGreater(max(radii), min(radii))

    def test_dark_canvas_frontier_and_subtitle(self) -> None:
        """The chart keeps the dark palette and names both log axes."""
        svg = render_frontier_svg(concurrency_data())
        self.assertIn('fill="#1E1E2E"', svg)
        self.assertIn('fill="#181825"', svg)
        self.assertIn('stroke="#313244"', svg)
        self.assertIn('stroke="#585B70"', svg)
        self.assertIn('stroke="#7F849C" stroke-width="1.8" stroke-dasharray="6,5"', svg)
        self.assertIn("Total suite minutes (log scale)", svg)
        self.assertIn("Total output tokens (log scale)", svg)
        self.assertIn("Concurrency: c=1, c=4", svg)


class RenderCategoriesSvgTest(unittest.TestCase):
    """The optional category chart renders dimension bars only when data exists."""

    def test_renders_one_bar_per_model_and_category(self) -> None:
        """Each available dimension score becomes one labeled bar."""
        svg = render_categories_svg(sample_data())
        self.assertIn("<svg ", svg)
        self.assertEqual(
            len(re.findall(r'data-category="one-off" data-model-id=', svg)),
            2,
        )
        self.assertIn("one-off", svg)
        self.assertIn('data-model-id="api"', svg)
        self.assertIn('data-model-id="basalt"', svg)

    def test_returns_empty_text_without_dimensions(self) -> None:
        """A fleet with no dimensions does not produce an empty chart file."""
        svg = render_categories_svg(crowded_data())
        self.assertEqual(svg, "")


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

    def test_static_subtitle_shows_batch_telemetry(self) -> None:
        """The static frontier lists c=N and iters in its subtitle."""
        svg = render_frontier_svg(concurrency_data())
        self.assertIn("Concurrency: c=1, c=4", svg)
        self.assertIn("Avg iters: 2.0, 3.5", svg)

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
