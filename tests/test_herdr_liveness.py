import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agentic_director.liveness.herdr import (
    Target,
    check,
    herdr_agents,
    main,
    targets_from,
)

REVIEW = Target("A-review", "w2Z:p2", "codex")
LEAD = Target("B-lead", "lead", "claude")


def agent(pane, status, name=None):
    return {"pane_id": pane, "agent_status": status, "name": name}


class HerdrLivenessTest(unittest.TestCase):
    def test_targets_from_config(self):
        cfg = {"target": [{"label": "A", "directory": "/w/a"},
                          {"label": "R", "pane": "w2Z:p2", "harness": "codex"}]}
        self.assertEqual(targets_from(cfg), [Target("R", "w2Z:p2", "codex")])
        self.assertEqual(targets_from({"target": [{"label": "O", "harness": "opencode"}]}), [])
        with self.assertRaises(ValueError):
            targets_from({"target": [{"label": "X", "harness": "codex"}]})

    def test_working_and_blocked_and_gone(self):
        state = {}
        self.assertIsNone(check([REVIEW, LEAD], [agent("w2Z:p2", "working"), agent("w5:p4", "working", "lead")],
                                state, 0, 60))
        self.assertEqual(check([REVIEW], [agent("w2Z:p2", "blocked")], state, 0, 60)[0], "blocked")
        self.assertEqual(check([LEAD], [agent("w2Z:p2", "idle")], state, 0, 60)[0], "gone")

    def test_idle_needs_the_full_window_and_resets(self):
        state = {}
        idle = [agent("w2Z:p2", "done")]
        self.assertIsNone(check([REVIEW], idle, state, 100, 60))
        self.assertIsNone(check([REVIEW], idle, state, 159, 60))
        kind, detail = check([REVIEW], idle, state, 160, 60)
        self.assertEqual(kind, "idle")
        self.assertIn("idle_for=60s", detail)
        self.assertIsNone(check([REVIEW], [agent("w2Z:p2", "working")], state, 170, 60))
        self.assertIsNone(check([REVIEW], idle, state, 200, 60))

    def test_parses_herdr_output_and_main_stops(self):
        out = json.dumps({"result": {"agents": [agent("w2Z:p2", "blocked")]}})
        self.assertEqual(herdr_agents(lambda: out)[0]["agent_status"], "blocked")
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.toml"
            cfg.write_text('idle_stop_seconds = 1\n[[target]]\nlabel = "R"\npane = "w2Z:p2"\nharness = "codex"\n')
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main([str(cfg), "--slice", "5"], runner=lambda: out)
        self.assertEqual(code, 10)
        self.assertTrue(buf.getvalue().startswith("STOP blocked label=R"))

    def test_malformed_agent_list_is_a_stop_not_a_traceback(self):
        for agents in (None, {"a": 1}, "x", [agent("p", "idle"), "x"], [agent(1, "idle")],
                       [{"name": "lead", "agent_status": "blocked"}], [agent("", "idle")],
                       [{"pane_id": "p", "name": 3}]):
            out = json.dumps({"result": {"agents": agents}})
            with self.subTest(agents=agents), self.assertRaises(ValueError):
                herdr_agents(lambda _out=out: _out)
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.toml"
            cfg.write_text('idle_stop_seconds = 1\n[[target]]\nlabel = "R"\npane = "p"\nharness = "codex"\n')
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main([str(cfg)], runner=lambda: '{"result": {"agents": null}}')
        self.assertEqual(code, 10)
        self.assertTrue(buf.getvalue().startswith("STOP herdr-unreachable"))

    def run_main(self, toml, runner=lambda: '{"result": {"agents": []}}'):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.toml"
            cfg.write_text(toml)
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main([str(cfg), "--slice", "1"], runner=runner)
        return code, buf.getvalue()

    def test_mixed_config_watches_the_claude_target(self):
        toml = ('idle_stop_seconds = 0\n[[target]]\nlabel = "O"\ndirectory = "/w"\nharness = "opencode"\n'
                '[[target]]\nlabel = "C"\npane = "p"\nharness = "claude"\n')
        code, out = self.run_main(toml)
        self.assertEqual(code, 10)
        self.assertTrue(out.startswith("STOP gone label=C"))

    def test_unnamed_agent_and_unrelated_unknown_status(self):
        listing = [{"pane_id": "p", "agent_status": "idle"}, agent("q", "newstatus", "other")]
        out = json.dumps({"result": {"agents": listing}})
        self.assertEqual(herdr_agents(lambda: out), listing)
        self.assertIsNone(check([Target("C", "p", "claude")], listing, {}, 0, 60))
        found = check([Target("C", "q", "claude")], listing, {}, 0, 60)
        self.assertEqual(found[0], "herdr-unreachable")
        self.assertIn("newstatus", found[1])

    def test_zero_idle_stop_disables_idle_stops(self):
        state = {}
        self.assertIsNone(check([REVIEW], [agent("w2Z:p2", "idle")], state, 0, 0))
        self.assertIsNone(check([REVIEW], [agent("w2Z:p2", "idle")], state, 500, 0))

    def test_unsafe_settings_are_policy_stops(self):
        target = '[[target]]\nlabel = "C"\npane = "p"\nharness = "claude"\n'
        for head in ("poll_seconds = -1\n", 'poll_seconds = "x"\n', "poll_seconds = true\n",
                     "idle_stop_seconds = 1\n", "idle_stop_seconds = 5\n"):
            with self.subTest(head=head):
                code, out = self.run_main(head + target)  # slice is 1, so idle_stop must be 0
                self.assertEqual(code, 10)
                self.assertTrue(out.startswith("STOP policy"))

    def test_bad_harness_is_a_policy_stop(self):
        for bad in ('"Claude"', '"codex "', '""', "1"):
            with self.subTest(bad=bad):
                code, out = self.run_main(f'idle_stop_seconds = 0\n[[target]]\nlabel = "C"\npane = "p"\nharness = {bad}\n')
                self.assertEqual(code, 10)
                self.assertTrue(out.startswith("STOP policy"))


if __name__ == "__main__":
    unittest.main()
