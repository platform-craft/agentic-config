import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentic_director import census, cli
from agentic_director.adapters import claude_hook, opencode
from agentic_director.liveness import herdr

ROOT = Path(__file__).resolve().parent.parent


class Dispatch(unittest.TestCase):
    def test_help_names_the_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            cli.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        for word in ("watch", "herdr", "claude-hook", "census"):
            self.assertIn(word, out.getvalue())

    def test_unknown_word_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            cli.main(["nope"])
        self.assertEqual(raised.exception.code, 2)

    def test_each_word_reaches_only_its_module_with_the_rest_unchanged(self):
        modules = {"watch": opencode, "herdr": herdr, "claude-hook": claude_hook, "census": census}
        for word in modules:
            with self.subTest(word=word):
                mocks = {w: mock.patch.object(m, "main", return_value=7) for w, m in modules.items()}
                started = {w: p.start() for w, p in mocks.items()}
                try:
                    self.assertEqual(cli.main([word, "x", "--slice", "5"]), 7)
                finally:
                    for p in mocks.values():
                        p.stop()
                started[word].assert_called_once_with(["x", "--slice", "5"])
                for other, m in started.items():
                    if other != word:
                        m.assert_not_called()

    def test_stop_exit_passes_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "c.toml"
            cfg.write_text('[[target]]\nlabel = "C"\npane = "p"\nharness = "bogus"\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["herdr", str(cfg)]), herdr.STOP_EXIT)

    def test_module_form_runs_without_install(self):
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        run = subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "--help"],
                             capture_output=True, text=True, env=env, cwd=tempfile.gettempdir(), check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("claude-hook", run.stdout)


if __name__ == "__main__":
    unittest.main()
