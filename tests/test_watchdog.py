import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agentic_director.adapters import opencode as watchdog


def prompt(pid: str, command: str) -> dict:
    return {"id": pid, "permission": "bash", "patterns": [command], "metadata": {"command": command}}


class WatchdogRun(unittest.TestCase):
    status: dict = {"s": {"type": "busy"}}  # the stub server's /session/status answer; {} means idle

    def run_watchdog(self, toml: str, prompts: list, reply, slice_s: int = 5, grants: str | None = None,
                     raw: bool = False, second_target: bool = False, status=None, target_extra: str = ""):
        """Run one slice against a stub server; return (exit code, stdout)."""
        tmp = self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        cfg = tmp / "w.toml"
        cfg.write_text(toml if raw else f'poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\n'
                       f'disk_paths = ["{tmp}"]\nmax_unpublished_lines = 0\nlog = "{tmp}/log"\n'
                       f'log_jsonl = "{tmp}/state/log.jsonl"\n'
                       f'{toml}\n[[target]]\nlabel = "A"\ndirectory = "{tmp}"\n{target_extra}'
                       + (f'[[target]]\nlabel = "B"\ndirectory = "{tmp}/b"\n' if second_target else ""))
        env = {k: v for k, v in os.environ.items() if k != "AGENTIC_DIRECTOR_GRANTS"}
        if grants is not None:
            (tmp / "grants.toml").write_text(grants.replace("TMP", str(tmp)))
            env["AGENTIC_DIRECTOR_GRANTS"] = str(tmp / "grants.toml")
        clock = [1000.0]  # a fake clock: sleeping advances it, so a slice ends after a few polls
        fake_time = SimpleNamespace(time=lambda: clock[0], strftime=time.strftime,
                                    sleep=lambda s: clock.__setitem__(0, clock[0] + max(s, 1)))

        def fake_get(server, path, directory, attempts=3):
            if path == "/permission" and directory != str(tmp):
                return []  # only the first target has prompts
            if path == "/permission":
                return prompts() if callable(prompts) else prompts
            return {"/question": [],
                    "/session/status": self.status if status is None else status}[path]

        out = io.StringIO()
        code = 0
        with mock.patch.object(watchdog, "get", fake_get), \
                mock.patch.object(watchdog, "reply_once", reply), \
                mock.patch.object(watchdog, "time", fake_time), \
                mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out):
            try:
                watchdog.main([str(cfg), "--slice", str(slice_s)])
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

    def test_unreadable_command_is_rejected_with_a_hint_then_stops(self):
        reply = mock.Mock()
        p = {**prompt("p1", "echo 'x"), "sessionID": "s1"}
        code, out = self.run_watchdog("", [p], reply, slice_s=30)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP unparsable", out)
        self.assertEqual(reply.call_count, watchdog.REJECT_BUDGET)
        args = reply.call_args.args
        self.assertEqual(args[3], "reject")
        self.assertIn("close every quote", args[4])

    def polls(self, *batches):
        """A prompt source that serves one batch per poll, then the last batch again."""
        calls = []
        return lambda: batches[min(len(calls.append(1) or calls) - 1, len(batches) - 1)]

    def test_approval_in_a_later_poll_resets_the_reject_count(self):
        reply = mock.Mock()
        bad = {**prompt("p1", "echo 'x"), "sessionID": "s1"}
        good = {**prompt("p2", "git status"), "sessionID": "s1"}
        code, out = self.run_watchdog("", self.polls([bad], [bad], [good], [bad], [bad], [good]), reply, slice_s=6)
        self.assertEqual(code, 0)
        self.assertIn("SLICE END", out)

    def test_prompts_after_a_reject_in_the_same_poll_are_skipped(self):
        reply = mock.Mock()
        bad = {**prompt("p1", "echo 'x"), "sessionID": "s1"}
        good = {**prompt("p2", "git status"), "sessionID": "s1"}
        code, out = self.run_watchdog("", [bad, good], reply, slice_s=2)
        self.assertEqual(code, 0)
        self.assertEqual(reply.call_count, 2)  # one reject per poll, never a `once` for p2
        self.assertNotIn("approved", out)

    def test_forbidden_after_a_reject_in_the_same_poll_still_stops(self):
        reply = mock.Mock()
        bad = {**prompt("p1", "echo 'x"), "sessionID": "s1"}
        push = {**prompt("p2", "git push --force origin main"), "sessionID": "s1"}
        _code, out = self.run_watchdog("", [bad, push], reply)
        self.assertIn("STOP forbidden", out)
        self.assertIn("already rejected by the session cascade", out)

    def test_reject_cap_is_not_reset_by_approvals(self):
        reply = mock.Mock()
        bad = {**prompt("p1", "echo 'x"), "sessionID": "s1"}
        good = {**prompt("p2", "git status"), "sessionID": "s1"}
        code, out = self.run_watchdog("", self.polls(*([[bad], [good]] * 20)), reply, slice_s=60)
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP unparsable", out)
        self.assertIn(f"rejects={watchdog.REJECT_CAP + 1}", out)

    def test_forbidden_command_still_stops_without_a_reply(self):
        reply = mock.Mock()
        _code, out = self.run_watchdog("", [prompt("p1", "git push --force origin main")], reply)
        self.assertIn("STOP forbidden", out)
        reply.assert_not_called()

    def test_listed_prompt_is_replied(self):
        reply = mock.Mock()
        code, out = self.run_watchdog('mode = "allowlist"\nallow = [["git", "status"]]',
                                      [prompt("p1", "git status")], reply)
        self.assertEqual(code, 0)
        self.assertTrue(reply.called)
        self.assertIn("SLICE END", out)

    def decisions(self) -> list[dict]:
        return [json.loads(line) for line in (self.tmp / "state" / "log.jsonl").read_text().splitlines()]

    def test_stop_and_approval_are_logged_without_command_text(self):
        allow = 'mode = "allowlist"\nallow = [["git", "status"]]'
        code, _out = self.run_watchdog(allow, [prompt("p1", "git status MARKER")], mock.Mock(), slice_s=2)
        self.assertEqual(code, 0)
        self.assertEqual({(e["verdict"], e["id"], e["label"]) for e in self.decisions()}, {("once", "p1", "A")})
        code, out = self.run_watchdog(allow, [prompt("p2", "make install SECRET123")], mock.Mock())
        self.assertIn("STOP unlisted", out)
        [entry] = self.decisions()
        self.assertEqual((entry["verdict"], entry["kind"], entry["tool"], entry["prefix"]),
                         ("stop", "unlisted", "bash", ["make", "install"]))
        self.assertNotIn("SECRET123", (self.tmp / "state" / "log.jsonl").read_text())

    def test_log_failure_keeps_the_stop(self):
        with mock.patch.object(watchdog, "append_log", side_effect=PermissionError("x")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code, out = self.run_watchdog('deny = ["^git status"]', [prompt("p1", "git status")], mock.Mock())
        self.assertEqual(code, watchdog.STOP_EXIT)
        self.assertIn("STOP denied", out)
        self.assertIn("log not written (PermissionError)", err.getvalue())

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
        _code, out = self.run_watchdog(toml, [], reply)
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
                _code, out = self.run_watchdog(toml, [], mock.Mock(), raw=True)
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
        for line in ('disk_paths = "x"', "unpublished_exclude = [1]", "disk_paths = [1]"):
            code, out = self.run_watchdog(f'{line}\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n',
                                          [], mock.Mock(), raw=True)
            self.assertEqual(code, watchdog.STOP_EXIT, line)
            self.assertIn("STOP policy", out)

    def test_bare_string_and_negative_settings_are_policy_stops(self):
        tail = '\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n'
        for line in ('unpublished_exclude = "*.lock"', 'disk_paths = "/x"', "poll_seconds = -1",
                     "idle_stop_seconds = -1", "min_free_gb = -1", "max_unpublished_lines = -1",
                     "unpublished_check_seconds = -1", "poll_seconds = true",
                     "min_free_gb = nan", "poll_seconds = inf"):
            code, out = self.run_watchdog(line + tail, [], mock.Mock(), raw=True)
            self.assertEqual(code, watchdog.STOP_EXIT, line)
            self.assertIn("STOP policy", out, line)

    def test_idle_principal_beside_a_busy_session(self):
        busy = {"other": {"type": "busy"}}
        idle_cfg = ""
        _code, out = self.run_watchdog(idle_cfg, [], mock.Mock(), status=busy, target_extra='session = "me"\n')
        self.assertIn("STOP idle", out)
        _code, out = self.run_watchdog(idle_cfg, [], mock.Mock(), status={"me": {"type": "idle"}},
                                      target_extra='session = "me"\n')
        self.assertIn("STOP idle", out)
        _code, out = self.run_watchdog(idle_cfg, [], mock.Mock(), status={"me": {"type": "busy"}},
                                      target_extra='session = "me"\n')
        self.assertIn("SLICE END", out)
        _code, out = self.run_watchdog(idle_cfg, [], mock.Mock(), status=busy)  # no session: old rule
        self.assertIn("SLICE END", out)

    def test_bad_session_and_default_branch_are_policy_stops(self):
        for extra, line in (("session = 5\n", ""), ('session = ""\n', ""), ("", "default_branch = 5"),
                            ("", 'default_branch = ""')):
            code, out = self.run_watchdog(line, [], mock.Mock(), target_extra=extra)
            self.assertEqual(code, watchdog.STOP_EXIT, (extra, line))
            self.assertIn("STOP policy", out)

    def test_no_base_is_an_unpublished_no_base_stop(self):
        repo = self.repo()
        with mock.patch.object(watchdog, "get", side_effect=AssertionError("no network")), \
                contextlib.redirect_stdout(io.StringIO()) as buf, self.assertRaises(SystemExit) as cm:
            watchdog.main([self.write_cfg(repo)])
        self.assertEqual(cm.exception.code, watchdog.STOP_EXIT)
        self.assertIn("STOP unpublished-no-base label=A", buf.getvalue())

    def repo(self) -> Path:
        tmp = self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        run = lambda *a, cwd=tmp: subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True)  # noqa: E731
        run("init", "-q", "-b", "work")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
        return tmp

    def write_cfg(self, repo: Path) -> str:
        cfg = repo.parent / (repo.name + ".toml")
        cfg.write_text(f'min_free_gb = 0\ndisk_paths = ["{repo}"]\nlog = "{repo}.log"\n'
                       f'[[target]]\nlabel = "A"\ndirectory = "{repo}"\n')
        self.addCleanup(cfg.unlink)
        return str(cfg)

    def test_default_branch_is_the_base_without_origin_head(self):
        repo = self.repo()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        (repo / "f.txt").write_text("a\nb\n")
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 2)
        with self.assertRaises(watchdog.NoBase):
            watchdog.unpublished_lines(str(repo), [], "trunk")

    def test_symlink_counts_zero_and_unterminated_line_counts_one(self):
        repo = self.repo()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "big").write_bytes(b"x\n" * 100000)
        (repo / "link").symlink_to(outside / "big")
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 0)
        (repo / "one.txt").write_text("no newline")
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 1)
        (repo / "one.txt").write_bytes(b"a\n" * (1 << 20) + b"tail")  # spans chunks
        self.assertEqual(watchdog.unpublished_lines(str(repo), [], "main", 1 << 30), (1 << 20) + 1)
        self.assertLess(watchdog.unpublished_lines(str(repo), [], "main", 10), 2 << 20)  # stops early

    def test_not_a_repository_is_a_check_failure_not_no_base(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        with self.assertRaises(subprocess.CalledProcessError):
            watchdog.unpublished_lines(str(d), [])

    def test_fifo_is_skipped(self):
        repo = self.repo()
        subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        os.mkfifo(repo / "pipe")
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 0)

    def test_file_outside_the_root_counts_zero(self):
        repo = self.repo()
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "f").write_text("a\nb\n")
        self.assertEqual(watchdog.count_lines(outside / "f", repo.resolve(), 100), 0)

    def test_malformed_status_is_server_unreachable(self):
        for bad in ([], "x", {"me": 1}, {"me": "busy"}, {"me": {"type": 5}}, {"me": {}}):
            for extra in ("", 'session = "me"\n'):
                code, out = self.run_watchdog("", [], mock.Mock(), status=bad, target_extra=extra)
                self.assertEqual(code, watchdog.STOP_EXIT, (bad, extra))
                self.assertIn("STOP server-unreachable", out)

    def test_idle_timer_resets_when_the_session_turns_busy(self):
        seq = iter([{}, {"me": {"type": "busy"}}, {}, {}, {}, {}])
        tmp = self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        cfg = tmp / "w.toml"
        cfg.write_text(f'poll_seconds = 1\nidle_stop_seconds = 2\nmin_free_gb = 0\ndisk_paths = ["{tmp}"]\n'
                       f'max_unpublished_lines = 0\nlog = "{tmp}/log"\n[[target]]\nlabel = "A"\n'
                       f'directory = "{tmp}"\nsession = "me"\n')
        clock = [1000.0]
        fake_time = SimpleNamespace(time=lambda: clock[0], strftime=time.strftime,
                                    sleep=lambda s: clock.__setitem__(0, clock[0] + max(s, 1)))
        polls = []

        def fake_get(server, path, directory, attempts=3):
            if path == "/session/status":
                polls.append(clock[0])
                return next(seq)
            return []

        out = io.StringIO()
        with mock.patch.object(watchdog, "get", fake_get), mock.patch.object(watchdog, "time", fake_time), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            watchdog.main([str(cfg), "--slice", "60"])
        # idle at poll 1, busy at poll 2 (reset), idle again from poll 3: stops at poll 5, not poll 3
        self.assertEqual(len(polls), 5)
        self.assertIn("STOP idle", out.getvalue())

    def test_repository_config_cannot_run_a_command(self):
        for vector in ("clean_attr", "clean_info", "process", "external", "textconv"):
            with self.subTest(vector):
                repo = self.repo()
                git = lambda *a, repo=repo: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",  # noqa: E731
                                                 *a], check=True, capture_output=True)
                (repo / "f").write_text("a\n")
                git("add", "f")
                git("commit", "-q", "-m", "f")
                git("update-ref", "refs/remotes/origin/main", "HEAD~1")
                (repo / "f").write_text("b\n")
                mark = repo.parent / (repo.name + "-marker")
                self.addCleanup(lambda m=mark: m.unlink(missing_ok=True))
                cmd = f"touch {mark}; cat"
                if vector == "external":
                    git("config", "diff.external", f"touch {mark}; true")
                elif vector == "textconv":
                    git("config", "diff.f.textconv", cmd)
                    (repo / ".gitattributes").write_text("f diff=f\n")
                else:
                    git("config", "filter.f.process" if vector == "process" else "filter.f.clean", cmd)
                    attrs = repo / (".git/info/attributes" if vector == "clean_info" else ".gitattributes")
                    attrs.write_text("f filter=f\n")
                watchdog.unpublished_lines(str(repo), [])
                self.assertFalse(mark.exists(), vector)

    def test_file_over_the_byte_cap_counts_as_over_the_limit(self):
        repo = self.repo()
        subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        with open(repo / "big", "wb") as f:
            f.truncate(1 << 20)  # sparse, no newline
        with mock.patch.object(watchdog, "MAX_FILE_BYTES", 1 << 10):
            self.assertGreater(watchdog.unpublished_lines(str(repo), [], "main", 700), 700)

    def test_retry_status_is_not_idle(self):
        _code, out = self.run_watchdog("", [], mock.Mock(), status={"me": {"type": "retry"}},
                                      target_extra='session = "me"\n')
        self.assertIn("SLICE END", out)

    def git_in(self, repo: Path, *a: str, inp: bytes | None = None) -> str:
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              check=True, capture_output=True, input=inp).stdout.decode().strip()

    def test_binary_attribute_counts_like_plain_numstat(self):
        repo = self.repo()
        (repo / "f").write_text("a\n")
        (repo / ".gitattributes").write_text("f -diff\n")
        self.git_in(repo, "add", "f", ".gitattributes")
        self.git_in(repo, "commit", "-q", "-m", "f")
        self.git_in(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        (repo / "f").write_text("b\nc\n")
        self.assertIn("-\t-\tf", self.git_in(repo, "diff", "--numstat", "HEAD"))
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 0)

    def test_filter_driver_name_with_equals_sign_is_blanked(self):
        repo = self.repo()
        (repo / "f").write_text("a\n")
        self.git_in(repo, "add", "f")
        self.git_in(repo, "commit", "-q", "-m", "f")
        self.git_in(repo, "update-ref", "refs/remotes/origin/main", "HEAD~1")
        mark = repo.parent / (repo.name + "-eq")
        self.addCleanup(lambda: mark.unlink(missing_ok=True))
        self.git_in(repo, "config", "filter.a=b.clean", f"touch {mark}; cat")
        (repo / ".git/info/attributes").write_text("* filter=a=b\n")
        (repo / "f").write_text("b\n")
        watchdog.unpublished_lines(str(repo), [])
        self.assertFalse(mark.exists())

    def test_partial_clone_lazy_fetch_cannot_run_a_command(self):
        repo = self.repo()
        mark = repo.parent / (repo.name + "-lazy")
        self.addCleanup(lambda: mark.unlink(missing_ok=True))
        for k, v in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "evil"),
                     ("remote.evil.promisor", "true"), ("remote.evil.url", f"ext::touch {mark}"),
                     ("protocol.ext.allow", "always")):
            self.git_in(repo, "config", k, v)
        (repo / "f").write_text("x\n")
        self.git_in(repo, "add", "f")  # the diff must read this path's blob from the base tree
        missing = "0123456789012345678901234567890123456789"
        tree = self.git_in(repo, "mktree", "--missing", inp=f"100644 blob {missing}\tf\n".encode())
        commit = self.git_in(repo, "commit-tree", tree, "-m", "m")
        self.git_in(repo, "update-ref", "refs/heads/up", commit)
        self.git_in(repo, "config", "branch.work.remote", ".")
        self.git_in(repo, "config", "branch.work.merge", "refs/heads/up")
        with contextlib.suppress(subprocess.SubprocessError):
            watchdog.unpublished_lines(str(repo), [])
        self.assertFalse(mark.exists())

    def test_one_failed_check_stops_at_once(self):
        tmp = Path(tempfile.mkdtemp())  # not a repository, so the check fails
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        cfg = tmp / "w.toml"
        cfg.write_text(f'poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\n'
                       f'disk_paths = ["{tmp}"]\nlog = "{tmp}/log"\n[[target]]\nlabel = "A"\n'
                       f'directory = "{tmp}"\n')
        out = io.StringIO()
        with mock.patch.object(watchdog, "get", lambda *a, **k: {} if a[1] == "/session/status" else []), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            watchdog.main([str(cfg), "--slice", "60"])
        self.assertEqual(cm.exception.code, watchdog.STOP_EXIT)
        self.assertIn("STOP unpublished-check-failed label=A error=", out.getvalue())

    def test_old_git_is_a_policy_stop_only_when_the_unpublished_check_is_on(self):
        fake = subprocess.CompletedProcess([], 0, stdout="git version 2.44.1\n")
        tail = '\n[[target]]\nlabel = "A"\ndirectory = "/tmp"\n'
        base = 'poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\ndisk_paths = ["/tmp"]\n'
        with mock.patch.object(watchdog.subprocess, "run", return_value=fake):
            code, out = self.run_watchdog(base + "max_unpublished_lines = 5" + tail, [], mock.Mock(), raw=True)
            self.assertEqual(code, watchdog.STOP_EXIT)
            self.assertIn("STOP policy error=ValueError('git 2.45 or later is required')", out)
            code, out = self.run_watchdog(base + "max_unpublished_lines = 0" + tail, [], mock.Mock(), raw=True)
            self.assertIn("SLICE END", out)

    def test_non_utf8_file_name_does_not_crash_the_check(self):
        repo = self.repo()
        self.git_in(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        (repo / os.fsdecode(b"bad\xffname")).write_text("a\nb\n")
        self.assertEqual(watchdog.unpublished_lines(str(repo), []), 2)

    def test_unexpected_check_error_is_a_stop(self):
        tmp = self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        cfg = tmp / "w.toml"
        cfg.write_text(f'poll_seconds = 1\nidle_stop_seconds = 1\nmin_free_gb = 0\ndisk_paths = ["{tmp}"]\n'
                       f'log = "{tmp}/log"\n[[target]]\nlabel = "A"\ndirectory = "{tmp}"\n')
        out = io.StringIO()
        with mock.patch.object(watchdog, "unpublished_lines", side_effect=UnicodeDecodeError("utf-8", b"", 0, 1, "x")), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            watchdog.main([str(cfg), "--slice", "60"])
        self.assertIn("STOP unpublished-check-failed label=A", out.getvalue())

    def test_zero_idle_stop_disables_the_per_session_rule(self):
        _code, out = self.run_watchdog("", [], mock.Mock(), status={"other": {"type": "busy"}},
                                      target_extra='session = "me"\n')
        self.assertIn("STOP idle", out)
        cfg = ('poll_seconds = 1\nidle_stop_seconds = 0\nmin_free_gb = 0\ndisk_paths = ["/tmp"]\n'
               'max_unpublished_lines = 0\nlog = "/tmp/impl-u5-r5-log"\n'
               '[[target]]\nlabel = "A"\ndirectory = "/tmp"\nsession = "me"\n')
        _code, out = self.run_watchdog(cfg, [], mock.Mock(), raw=True, status={"other": {"type": "busy"}})
        self.assertIn("SLICE END", out)

    def test_global_excludes_file_still_applies(self):
        repo = self.repo()
        self.git_in(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(home, ignore_errors=True))
        (home / "ignore").write_text("*.gen\n")
        (home / "gitconfig").write_text(f"[core]\n\texcludesFile = {home}/ignore\n")
        (repo / "x.gen").write_text("a\nb\nc\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(home / "gitconfig")}):
            self.assertEqual(watchdog.unpublished_lines(str(repo), []), 0)


if __name__ == "__main__":
    unittest.main()
