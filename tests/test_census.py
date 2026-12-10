import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from agentic_director import census
from agentic_director.decision_log import command_prefix, log_entry


def stop(kind: str, tool: str = "bash", prefix: list[str] | None = None, label: str = "A", **extra: str) -> dict:
    entry = {"time": "2026-12-10T10:00:00+0000", "tool": tool, "label": label, "verdict": "stop", "kind": kind}
    return {**entry, **({"prefix": prefix} if prefix is not None else {}), **extra}


class Prefix(unittest.TestCase):
    def prefix(self, command: str, detail: str | None = None) -> list[str]:
        return command_prefix(command, command if detail is None else detail)

    def test_plain_words(self):
        self.assertEqual(self.prefix("git push origin feat/x"), ["git", "push"])
        self.assertEqual(self.prefix("./gradlew"), ["./gradlew"])
        self.assertEqual(self.prefix("git status && make install", "make install"), ["make", "install"])

    def test_assignment_and_option_end_the_prefix(self):
        self.assertEqual(self.prefix("FOO=bar make"), [])
        self.assertEqual(self.prefix("python3 -m unittest"), ["python3"])

    def test_quoted_and_secret_words_are_not_logged(self):
        self.assertEqual(self.prefix('curl "hunter two" x', "curl hunter two x"), ["curl"])
        self.assertEqual(self.prefix("echo GITEA_TOKEN"), ["echo"])
        self.assertEqual(self.prefix("echo " + "a" * 40), ["echo"])

    def test_second_word_must_look_like_a_subcommand(self):
        self.assertEqual(self.prefix("mytool hunter2Passw0rd"), ["mytool"])
        self.assertEqual(self.prefix('mytool "s3cr3t"', "mytool s3cr3t"), ["mytool"])
        self.assertEqual(self.prefix("mytool AKIAIOSFODNN7EXAMPLE"), ["mytool"])
        self.assertEqual(self.prefix("./deploy.sh 0123456789abcdef0123456789abcdef"), ["./deploy.sh"])
        self.assertEqual(self.prefix("git cherry-pick x"), ["git", "cherry-pick"])

    def test_opencode_path_is_logged_for_file_tools_only(self):
        def entry(tool: str, path: str) -> dict:
            req = {"harness": "opencode", "tool": tool, "label": "A", "path": path}
            return log_entry({"request": req, "verdict": "once", "kind": "", "detail": "file tool"})
        self.assertNotIn("path", entry("webfetch", "https://h/x?access_token=abc"))
        self.assertNotIn("path", entry("grep", "secret.*"))
        self.assertEqual(entry("edit", "/w/a.py")["path"], "/w/a.py")

    def test_cd_target_is_not_logged(self):
        self.assertEqual(self.prefix("cd sub"), ["cd"])

    def test_empty_unmatched_and_unreadable_give_nothing(self):
        self.assertEqual(self.prefix(""), [])
        self.assertEqual(self.prefix("make", "other"), [])
        self.assertEqual(self.prefix("echo 'x"), [])

    def test_only_unlisted_shell_stops_carry_a_prefix(self):
        req = {"tool": "bash", "label": "A", "command": "make install SECRET"}
        unlisted = log_entry({"request": req, "verdict": "stop", "kind": "unlisted", "detail": "make install SECRET"})
        self.assertEqual(unlisted["prefix"], ["make", "install"])
        forbidden = log_entry({"request": req, "verdict": "stop", "kind": "forbidden", "detail": "rule"})
        self.assertNotIn("prefix", forbidden)
        mcp = log_entry({"request": {"tool": "mcp__gitea__x", "args": "{}"}, "verdict": "stop",
                         "kind": "unlisted", "detail": "tool mcp__gitea__x"})
        self.assertNotIn("prefix", mcp)


class Census(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def log(self, name: str, lines: list) -> Path:
        path = self.dir / name
        path.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))
        return path

    def run_census(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = census.main(list(argv))
        return code, out.getvalue()

    def test_ranking_and_suggestions(self):
        hook = self.log("hook.jsonl", [
            stop("unlisted", prefix=["git", "push"]), stop("unlisted", prefix=["git", "push"]),
            stop("unlisted", tool="mcp__gitea__issue_write"), stop("forbidden", rule="x"),
            stop("unlisted", prefix=["python3"]), {"verdict": "once", "tool": "bash", "kind": ""},
        ])
        oc = self.log("oc.jsonl", [stop("outside", label="B", id="p1"), stop("outside", label="B", id="p1"),
                                   stop("unlisted", prefix=[]), stop("denied", rule="^gh")])
        code, out = self.run_census(str(hook), str(oc))
        self.assertEqual(code, 0)
        rows = out.split("stops:\n")[1].splitlines()
        self.assertIn('2  unlisted  tool=bash  prefix=git push  label=A  ->  allow = [["git", "push"]]', rows[0])
        self.assertIn('allow = [["mcp__gitea__issue_write"]]', out)
        self.assertIn('allow = [["python3"]]  (one word: read the full command first)', out)
        self.assertIn("prefix=-  label=A  ->  allow: no safe prefix was logged", out)
        self.assertIn("tool=bash  prefix=-  label=B  ->  forbidden: needs the user", out)
        self.assertIn("deny: a project deny pattern matched", out)
        self.assertIn("verdicts: once=1 stop=8", out)  # the repeated prompt id p1 counts once
        self.assertEqual(out, self.run_census(str(hook), str(oc))[1])

    def test_corrupt_lines_and_missing_logs_are_skipped_and_counted(self):
        log = self.log("x.jsonl", ["not json", "[1]", '{"verdict": 3}', "", json.dumps(stop("unlisted", prefix=["ls"]))])
        _code, out = self.run_census(str(log), str(self.dir / "missing.jsonl"))
        self.assertIn("skipped lines: 4, missing or unreadable logs: 1", out)
        self.assertIn("verdicts: stop=1", out)

    def test_since_filters_older_lines(self):
        log = self.log("x.jsonl", [{**stop("unlisted", prefix=["ls"]), "time": "2026-12-01T00:00:00+0000"},
                                   stop("unlisted", prefix=["make"])])
        _code, out = self.run_census(str(log), "--since", "2026-12-05")
        self.assertIn("verdicts: stop=1", out)
        self.assertNotIn("prefix=ls", out)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_census(str(log), "--since", "yesterday")[0], 2)

    def test_empty_logs_report_none(self):
        _code, out = self.run_census(str(self.log("e.jsonl", [])))
        self.assertIn("verdicts: none", out)
        self.assertIn("stops:\n  none", out)


if __name__ == "__main__":
    unittest.main()
