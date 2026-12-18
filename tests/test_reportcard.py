import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from agentic_director.reportcard.__main__ import main, render
from agentic_director.reportcard.evidence import read_run
from agentic_director.reportcard.score import score

FIXTURE = Path(__file__).parent / "fixtures" / "reportcard.json"


class ReportCard(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.json"
        self.run_data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.good, self.bad = self.run_data["trials"]

    def card(self):
        self.source.write_text(json.dumps(self.run_data), encoding="utf-8")
        return score(*read_run(self.source))

    def test_cost_of_exhaustion_and_repair(self):
        card = self.card()
        self.assertEqual(card.costs["seconds"].per_success, 40 * 60)
        self.assertEqual(card.costs["seconds"].exhausted_share, 0.2)
        self.assertEqual(card.costs["wh"].per_success, 50)
        self.assertEqual(card.costs["tokens"].per_success, 14192)
        self.assertEqual(card.costs["rounds"].per_success, 3)
        self.assertEqual(card.counts["exhausted"], 1)
        self.assertEqual(card.counts["started"], 2)
        self.assertEqual(card.successes_by_round, [0, 1, 1, 1])
        self.assertTrue(card.trials[0].pressure)
        self.assertIsNone(card.trials[1].pressure)
        self.assertEqual(card.trials[1].peak_fraction, 1)
        self.assertEqual(card.trials[0].reasoning_share, 0.75)
        self.assertEqual(card.trials[0].by_slot, {"implementer": 1, "bug-squasher": 1})

    def test_one_round_preserves_inclusive_elapsed_time_and_gross_energy(self):
        self.run_data["trials"].pop()
        self.run_data["schedule"].pop()
        self.good["dispatches"].pop(0)
        self.good.update(seconds=26 * 60, review_seconds=360, orchestration_seconds=20,
                         review_wh=12, orchestration_wh=1)
        costs = self.card().costs
        self.assertEqual(costs["seconds"].per_success, 1560)
        self.assertEqual(costs["wh"].per_success, 40)
        for key in ("review_seconds", "orchestration_seconds", "review_wh", "orchestration_wh"):
            self.assertEqual(costs[key].per_success, self.good[key])

    def test_conflicting_dispatch_in_same_trial(self):
        events = self.good["dispatches"]
        events.append(dict(events[0], slot="bug-squasher"))
        self.assertRaisesRegex(ValueError, "conflicting dispatch", self.card)

    def test_three_repairs_in_one_pass_and_replay(self):
        initial, final = self.good["dispatches"]
        self.good["dispatches"] = [initial, initial, dict(initial, id="a"), dict(initial, id="b"), final, initial]
        row = self.card().trials[0]
        self.assertEqual(row.passes, 1)
        self.assertEqual(row.rounds_to_success, 4)
        self.assertEqual(row.rejections, {"review": 3})

    def test_assisted_zero_approval_and_recheck(self):
        self.good.update(off_script=1, recheck_passed=False)
        card = self.card()
        self.assertEqual(card.counts["assisted_success"], 1)
        self.assertEqual(card.counts["failed_recheck"], 1)
        self.assertEqual(card.counts["autonomous"], 0)
        self.assertIsNone(card.costs["wh"].per_success)
        self.assertEqual(card.costs["wh"].known, 50)

    def test_no_inference_from_missing_or_ambiguous_evidence(self):
        self.bad.update(stop="length", dispatches=None, wh=None, output_tokens=None)
        card = self.card()
        self.assertEqual(card.counts["exhausted"], 0)
        self.assertEqual(card.counts["ambiguous"], 1)
        for key in ("rounds", "wh", "tokens"):
            self.assertEqual(card.costs[key].coverage, 1)
            self.assertIsNone(card.costs[key].per_success)
        self.bad.update(stop="output_cap", reasoning_cutoff=True)
        self.assertEqual(self.card().counts["reasoning_runaway"], 1)

    def test_cutoff_requires_observed_reasoning_and_zero_tool_turns(self):
        for reasoning, turns in ((None, 0), (0, 0), (6000, None), (6000, 1)):
            with self.subTest(reasoning=reasoning, turns=turns):
                self.bad.update(stop="output_cap", reasoning_cutoff=True, reasoning_tokens=reasoning, tool_turns=turns)
                self.assertRaisesRegex(ValueError, "inconsistent reasoning cutoff", self.card)

    def test_abort_keeps_costs_and_flags_incomplete_schedule(self):
        self.bad.update(stop="aborted")
        card = self.card()
        self.assertTrue(card.incomplete)
        self.assertEqual(card.counts["completed"], 1)
        self.assertEqual(card.costs["seconds"].per_success, 2400)

    def test_schedule_and_failed_launch(self):
        self.run_data["schedule"].extend(["a", "b"])
        self.run_data["trials"].append({"id": "a", "stop": "blocked"})
        self.bad.update(stop="infrastructure", calls=0)
        card = self.card()
        self.assertTrue(card.incomplete)
        self.assertEqual(card.counts["completed"], 1)
        self.assertEqual(card.counts["pending"], 1)
        self.assertEqual(card.counts["blocked"], 1)
        self.assertEqual(card.costs["rounds"].known, 3)

    def test_one_shot(self):
        self.run_data.update(mode="one_shot", round_cap=1, lineup={"implementer": "example-A"})
        self.good.update(stop="passed", calls=1, dispatches=[{"id": "d2", "slot": "implementer", "pass": 1}])
        card = self.card()
        self.assertEqual(card.counts["autonomous"], 1)
        self.assertEqual(card.successes_by_round, [])
        self.assertNotIn("rounds", card.costs)
        self.good.update(calls=2)
        self.assertRaises(ValueError, self.card)

    def test_reject_excess_gates_before_scoring_trials(self):
        self.run_data["gates"] = [f"gate-{n}" for n in range(101)]
        self.assertRaisesRegex(ValueError, "too many gates", self.card)

    def test_reject_inconsistent_payloads(self):
        original = self.good.copy()
        for change in (
            {"id": "debug-2"}, {"id": "unknown"}, {"approval": {}}, {"checks": {}},
            {"artifact": "b" * 64}, {"approval": dict(self.good["approval"], signer="other")},
            {"dispatches": self.bad["dispatches"]}, {"dispatches": []}, {"dispatches": None},
            {"human_messages": False}, {"wh": -1}, {"wh": float("nan")}, {"input_tokens": "1"},
            {"reasoning_tokens": 2001}, {"stop": "passed"}, {"secret": "unknown"},
            {"review_seconds": 1921}, {"orchestration_seconds": 1921},
        ):
            with self.subTest(change=change):
                self.good.clear()
                self.good.update(original, **change)
                self.assertRaises(ValueError, self.card)

    def test_stable_inert_render_and_no_overwrite(self):
        self.run_data["metadata"]["hardware"]["cpu"] = '</pre><script>alert("x")</script>'
        self.card()
        first, second = self.root / "first", self.root / "second"
        render(self.source, first)
        render(self.source, second)
        for name in ("summary.txt", "report.html", "report.svg", "result.json"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        page = (first / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("default-src 'none'", page)
        self.assertIn("unsuccessful share 0.2   exhausted share 0.2", page)
        self.assertIn((first / "report.svg").read_text(encoding="utf-8"), page)
        result = json.loads((first / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["trials"][0]["by_slot"]["implementer"], 1)
        self.assertRaises(FileExistsError, render, self.source, first)

    def test_duplicate_keys_fail_before_output(self):
        self.source.write_text('{"id":0,"id":1}', encoding="utf-8")
        out = self.root / "out"
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.source), str(out)]), 2)
        self.assertFalse(out.exists())

    def test_invalid_stop_does_not_echo_input(self):
        self.bad.update(stop="private")
        with self.assertRaisesRegex(ValueError, "^invalid stop$"):
            self.card()
