import contextlib
import io
import os
import sys
import time
from types import SimpleNamespace
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import watchdog  # noqa: E402


def prompt(pid: str, command: str) -> dict:
    return {"id": pid, "permission": "bash", "patterns": [command], "metadata": {"command": command}}


class WatchdogRun(unittest.TestCase):
    status: dict = {"s": 1}  # the stub server's /session/status answer; {} means idle

    def run_watchdog(self, toml: str, prompts: list, reply, slice_s: int = 5, grants: str | None = None,
                     raw: bool = False, second_target: bool = False):
        """Run one slice against a stub server; return (exit code, stdout)."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        cfg = tmp / "w.toml"
        cfg.write_text(toml if raw else f'poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\n'
                       f'disk_paths = ["{tmp}"]\nmax_unpublished_lines = 0\nlog = "{tmp}/log"\n'
                       f'{toml}\n[[target]]\nlabel = "A"\ndirectory = "{tmp}"\n'
                       + (f'[[target]]\nlabel = "B"\ndirectory = "{tmp}/b"\n' if second_target else ""))
        env = {k: v for k, v in os.environ.items() if k != "AGENTIC_WATCHDOG_GRANTS"}
        if grants is not None:
            (tmp / "grants.toml").write_text(grants.replace("TMP", str(tmp)))
            env["AGENTIC_WATCHDOG_GRANTS"] = str(tmp / "grants.toml")
        clock = [1000.0]  # a fake clock: sleeping advances it, so a slice ends after a few polls
        fake_time = SimpleNamespace(time=lambda: clock[0], strftime=time.strftime,
                                    sleep=lambda s: clock.__setitem__(0, clock[0] + max(s, 1)))

        def fake_get(server, path, directory, attempts=3):
            if path == "/permission" and directory != str(tmp):
                return []  # only the first target has prompts
            return {"/question": [], "/permission": prompts, "/session/status": self.status}[path]

        out = io.StringIO()
        code = 0
        with mock.patch.object(watchdog, "get", fake_get), \
                mock.patch.object(watchdog, "reply_once", reply), \
                mock.patch.object(watchdog, "time", fake_time), \
                mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sys, "argv", ["watchdog.py", str(cfg), "--slice", str(slice_s)]), \
                contextlib.redirect_stdout(out):
            try:
                watchdog.main()
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_denied_prompt_is_not_replied(self):
        reply = mock.Mock()
        code, out = self.run_watchdog('deny = ["^git status"]', [prompt("p1", "git status")], reply)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP denied", out)
        reply.assert_not_called()

    def test_unlisted_prompt_in_allowlist_is_not_replied(self):
        reply = mock.Mock()
        code, out = self.run_watchdog('mode = "allowlist"\nallow = [["git", "status"]]',
                                      [prompt("p1", "ls -la")], reply)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP unlisted", out)
        reply.assert_not_called()

    def test_listed_prompt_is_replied(self):
        reply = mock.Mock()
        code, out = self.run_watchdog('mode = "allowlist"\nallow = [["git", "status"]]',
                                      [prompt("p1", "git status")], reply)
        self.assertEqual(code, 0)
        self.assertTrue(reply.called)
        self.assertIn("SLICE END", out)

    def test_failing_reply_ends_in_reply_failed(self):
        reply = mock.Mock(side_effect=OSError("boom"))
        code, out = self.run_watchdog("", [prompt("p1", "git status")], reply)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP reply-failed", out)
        self.assertEqual(reply.call_count, watchdog.REPLY_FAIL_BUDGET)
        self.assertNotIn("SLICE END", out)

    def test_reply_failures_across_a_short_slice_still_stop(self):
        reply = mock.Mock(side_effect=OSError("boom"))
        code, out = self.run_watchdog("", [prompt("p1", "git status")], reply, slice_s=2)
        self.assertLess(reply.call_count, watchdog.REPLY_FAIL_BUDGET)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP reply-failed", out)
        self.assertNotIn("SLICE END", out)

    def test_failures_on_the_first_of_two_targets_still_stop(self):
        reply = mock.Mock(side_effect=OSError("boom"))
        code, out = self.run_watchdog("", [prompt("p1", "git status")], reply, second_target=True)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP reply-failed", out)
        self.assertNotIn("SLICE END", out)

    def test_non_opencode_targets_are_not_polled(self):
        reply = mock.Mock()
        toml = ('[[target]]\nlabel = "C"\ndirectory = "/tmp/c"\nharness = "claude"\npane = "p"\n')
        code, out = self.run_watchdog(toml, [], reply)
        self.assertNotIn("label=C", out)
        self.assertIn("approvals={'A': 0}", out)

    def test_bad_harness_is_a_policy_stop(self):
        for bad in ('"Claude"', '"opencode "', '""', "1"):
            with self.subTest(bad=bad):
                code, out = self.run_watchdog(f'[[target]]\nlabel = "C"\ndirectory = "/tmp"\nharness = {bad}\n',
                                              [], mock.Mock())
                self.assertEqual(code, watchdog.STOP_EXIT)
                self.assertIn("STOP policy", out)

    def test_unpublished_check_covers_a_claude_target(self):
        toml = ('poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\nmax_unpublished_lines = 5\ndisk_paths = ["/tmp"]\n'
                '[[target]]\nlabel = "C"\ndirectory = "/tmp/c"\nharness = "claude"\npane = "p"\n')
        with mock.patch.object(watchdog, "unpublished_lines", return_value=999):
            code, out = self.run_watchdog(toml, [], mock.Mock(), raw=True)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP unpublished label=C", out)

    def test_zero_idle_stop_disables_idle_stops(self):
        self.status = {}
        for idle, expected in (("0", "SLICE END"), ("1", "STOP idle")):
            with self.subTest(idle=idle):
                toml = (f'poll_seconds = 1\nidle_stop_seconds = {idle}\nmin_free_gb = 0\n'
                        'max_unpublished_lines = 0\ndisk_paths = ["/tmp"]\n'
                        '[[target]]\nlabel = "A"\ndirectory = "/tmp"\n')
                code, out = self.run_watchdog(toml, [], mock.Mock(), raw=True)
                self.assertIn(expected, out)

    def test_idle_stop_must_be_below_the_slice(self):
        code, out = self.run_watchdog("", [], mock.Mock(), slice_s=1)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP policy", out)

    def test_bad_runtime_setting_is_a_policy_stop(self):
        code, out = self.run_watchdog('poll_seconds = "x"\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n',
                                      [], mock.Mock(), raw=True)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP policy", out)

    def test_bad_target_is_a_policy_stop(self):
        code, out = self.run_watchdog('target = "x"', [], mock.Mock(), raw=True)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP policy", out)

    def test_toml_syntax_error_is_a_policy_stop(self):
        code, out = self.run_watchdog("this is [not toml", [], mock.Mock(), raw=True)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP policy", out)

    def test_grants_env_is_ignored(self):
        grants = ('[[grant]]\nid = "g1"\napproved_by = "user"\nuser_words = "ls is fine"\n'
                  'directory = "TMP"\nargv = ["ls"]\nuntil = "task-close"\n')
        reply = mock.Mock()
        cfg = 'mode = "allowlist"\nallow = [["git", "status"]]'
        code, out = self.run_watchdog(cfg, [prompt("p1", "ls -la")], reply, grants=grants)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP unlisted", out)
        reply.assert_not_called()

    def test_bad_prompt_shape_is_server_unreachable(self):
        for bad in ({"id": "p1"}, [{"id": 5}], ["x"]):
            code, out = self.run_watchdog("", bad, mock.Mock())
            self.assertEqual(code, watchdog.STOP_EXIT)
            self.assertIn("STOP server-unreachable", out)

    def test_bad_list_settings_are_policy_stops(self):
        for line in ('disk_paths = "x"', 'unpublished_exclude = [1]', 'disk_paths = [1]'):
            code, out = self.run_watchdog(f'{line}\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n',
                                          [], mock.Mock(), raw=True)
            self.assertEqual(code, watchdog.STOP_EXIT, line)
            self.assertIn("STOP policy", out)

    def test_bare_string_and_negative_settings_are_policy_stops(self):
        tail = '\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n'
        for line in ('unpublished_exclude = "*.lock"', 'disk_paths = "/x"', 'poll_seconds = -1',
                     'idle_stop_seconds = -1', 'min_free_gb = -1', 'max_unpublished_lines = -1',
                     'unpublished_check_seconds = -1', 'poll_seconds = true',
                     'min_free_gb = nan', 'poll_seconds = inf'):
            code, out = self.run_watchdog(line + tail, [], mock.Mock(), raw=True)
            self.assertEqual(code, watchdog.STOP_EXIT, line)
            self.assertIn("STOP policy", out, line)


if __name__ == "__main__":
    unittest.main()
