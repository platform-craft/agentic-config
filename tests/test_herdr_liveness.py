import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agentic_watchdog.liveness.herdr import Target, check, herdr_agents, main, targets_from

REVIEW = Target("A-review", "w2Z:p2", "codex")
LEAD = Target("B-lead", "lead", "claude")


def agent(pane, status, name=None):
    return {"pane_id": pane, "agent_status": status, "name": name}


class HerdrLivenessTest(unittest.TestCase):
    def test_targets_from_config(self):
        cfg = {"target": [{"label": "A", "directory": "/w/a"},
                          {"label": "R", "pane": "w2Z:p2", "harness": "codex"}]}
        self.assertEqual(targets_from(cfg), [Target("R", "w2Z:p2", "codex")])
        with self.assertRaisesRegex(ValueError, "session/status"):
            targets_from({"target": [{"label": "O", "pane": "w1:p1", "harness": "opencode"}]})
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
            cfg.write_text('[[target]]\nlabel = "R"\npane = "w2Z:p2"\nharness = "codex"\n')
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main([str(cfg), "--slice", "5"], runner=lambda: out)
        self.assertEqual(code, 10)
        self.assertTrue(buf.getvalue().startswith("STOP blocked label=R"))


if __name__ == "__main__":
    unittest.main()
