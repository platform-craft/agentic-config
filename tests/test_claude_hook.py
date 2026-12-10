import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentic_director.adapters.claude_hook import handle, output
from agentic_director.policy import load_policy

ROOT = Path(__file__).resolve().parent.parent
PROJECT = """
deny = ["^gh release"]
[[target]]
label = "A"
directory = "/w/a"
"""
GRANTS = """
[[grant]]
id = "merge-main"
approved_by = "user"
user_words = "merging origin/main into your branch is fine"
directory = "/w/a*"
argv = ["git", "merge", "--no-edit", "origin/feature"]
until = "task-close"
"""


class HookTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        (self.dir / "p.toml").write_text(PROJECT)
        (self.dir / "allow.toml").write_text(PROJECT.replace("deny", 'mode = "allowlist"\nallow = [["git", "status"]]\ndeny'))
        (self.dir / "g.toml").write_text(GRANTS)
        self.policy = load_policy(self.dir / "p.toml", self.dir / "g.toml", today=dt.date(2026, 11, 27))

    def verdict(self, command=None, cwd="/w/a", tool="Bash", path=None, policy=None):
        args = {"command": command} if command is not None else {"file_path": path}
        r = handle({"tool_name": tool, "tool_input": args, "cwd": cwd}, policy or self.policy)
        return r["verdict"], r["kind"]

    def test_unreadable_command_is_denied_with_a_rewrite_hint(self):
        r = handle({"tool_name": "Bash", "tool_input": {"command": "echo 'x"}, "cwd": "/w/a"}, self.policy)
        self.assertEqual((r["verdict"], r["kind"]), ("reject", "unparsable"))
        out = output(r["verdict"], f"{r['kind']} {r['detail']}")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("close every quote", out["permissionDecisionReason"])

    def test_routine_and_forbidden(self):
        self.assertEqual(self.verdict("git status && ./gradlew check"), ("once", ""))
        self.assertEqual(self.verdict("git status; git push --force"), ("stop", "forbidden"))
        self.assertEqual(self.verdict("gh release create v1"), ("deny", "denied"))
        self.assertEqual(self.verdict("rm -rf build/tmp"), ("once", ""))

    def test_heredoc_prose_is_not_matched(self):
        self.assertEqual(self.verdict("cat <<'EOF' > r.md\nno printenv here\nEOF"), ("once", ""))

    def test_grant_covers_exact_segment_only(self):
        self.assertEqual(self.verdict("git merge --no-edit origin/feature"), ("once", "grant"))
        self.assertEqual(self.verdict("git merge --no-edit other"), ("stop", "forbidden"))
        self.assertEqual(self.verdict("git merge --no-edit origin/feature && git push origin main"),
                         ("stop", "forbidden"))

    def test_raw_checks_beat_grants(self):
        self.assertEqual(self.verdict("git merge --no-edit origin/feature; cat .env"), ("stop", "forbidden"))
        self.assertEqual(self.verdict("cd /elsewhere && git status"), ("stop", "outside"))
        self.assertEqual(self.verdict("git status", cwd="/other"), ("stop", "unknown-target"))
        self.assertEqual(self.verdict(tool="Write", path="/w/b/x.kt"), ("stop", "outside"))
        self.assertEqual(self.verdict(tool="Edit", path="/w/a/src/x.kt"), ("once", ""))
        self.assertEqual(self.verdict(tool="Read", path="/w/a/local.env"), ("stop", "forbidden"))

    def mcp(self, tool, tool_input):
        r = handle({"tool_name": tool, "tool_input": tool_input, "cwd": "/w/a"}, self.policy)
        return r["verdict"], r["kind"]

    def test_mcp_calls_pass_their_arguments(self):
        self.assertEqual(self.mcp("mcp__gitea__pull_request_merge", {}), ("stop", "forbidden"))
        self.assertEqual(self.mcp("mcp__gitea__pull_request_write", {"method": "merge", "index": 3}),
                         ("stop", "forbidden"))
        self.assertEqual(self.mcp("mcp__gitea__create_or_update_file", {"branch": "main", "content": "x"}),
                         ("stop", "forbidden"))
        self.assertEqual(self.mcp("mcp__filesystem__read_file", {"path": "/home/u/.ssh/id_ed25519"}),
                         ("stop", "forbidden"))
        self.assertEqual(self.mcp("mcp__gitea__get_pull_request", {"index": 3}), ("once", ""))
        self.assertEqual(self.mcp("mcp__gitea__create_issue", {"body": "x" * 70000}), ("stop", "forbidden"))

    def test_allowlist_mode(self):
        p = load_policy(self.dir / "allow.toml", today=dt.date(2026, 11, 27))
        self.assertEqual(self.verdict("git status", policy=p), ("once", ""))
        self.assertEqual(self.verdict("git status && make", policy=p), ("stop", "unlisted"))

    def test_main_prints_decision_and_logs(self):
        log = self.dir / "log.jsonl"
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AGENTIC_DIRECTOR_CONFIG": str(self.dir / "p.toml"),
               "AGENTIC_DIRECTOR_LOG": str(log)}
        for command, decision in (("git status", "allow"), ("git push -f", "ask")):
            event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/w/a"})
            out = subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "claude-hook"], input=event,
                                 capture_output=True, text=True, env=env, cwd=ROOT, check=True).stdout
            self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], decision)
        self.assertEqual(len(log.read_text().splitlines()), 2)
        env["AGENTIC_DIRECTOR_CONFIG"] = str(self.dir / "missing.toml")
        out = subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "claude-hook"], input="{}",
                             capture_output=True, text=True, env=env, cwd=ROOT, check=True).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")

    def run_hook(self, command, log, tool="Bash", tool_input=None):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AGENTIC_DIRECTOR_CONFIG": str(self.dir / "p.toml"),
               "AGENTIC_DIRECTOR_LOG": str(log)}
        event = json.dumps({"tool_name": tool, "tool_input": tool_input or {"command": command}, "cwd": "/w/a"})
        subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "claude-hook"], input=event,
                       capture_output=True, text=True, env=env, cwd=ROOT, check=True)

    def test_log_holds_no_command_text(self):
        log = self.dir / "state" / "log.jsonl"
        self.run_hook("echo SECRETVALUE123 && cat .env", log)
        self.run_hook("git status --short MARKERTEXT", log)
        self.run_hook(None, log, tool="mcp__gitea__create_issue", tool_input={"body": "MCPBODY456"})
        text = log.read_text()
        for leaked in ("SECRETVALUE123", "MARKERTEXT", "MCPBODY456", "git status"):
            self.assertNotIn(leaked, text)
        lines = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([entry["verdict"] for entry in lines], ["stop", "once", "once"])
        self.assertEqual(lines[0]["kind"], "forbidden")

    def test_unlisted_stop_logs_only_the_safe_prefix(self):
        log = self.dir / "state" / "log.jsonl"
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AGENTIC_DIRECTOR_CONFIG": str(self.dir / "allow.toml"),
               "AGENTIC_DIRECTOR_LOG": str(log)}
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status && make install MARKER"},
                            "cwd": "/w/a"})
        subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "claude-hook"], input=event,
                       capture_output=True, text=True, env=env, cwd=ROOT, check=True)
        self.assertNotIn("MARKER", log.read_text())
        entry = json.loads(log.read_text())
        self.assertEqual((entry["kind"], entry["prefix"]), ("unlisted", ["make", "install"]))

    def test_new_log_is_private(self):
        log = self.dir / "state" / "log.jsonl"
        self.run_hook("git status", log)
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        self.assertEqual(log.parent.stat().st_mode & 0o777, 0o700)

    def decision(self, command, log):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AGENTIC_DIRECTOR_CONFIG": str(self.dir / "p.toml"),
               "AGENTIC_DIRECTOR_LOG": str(log)}
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/w/a"})
        out = subprocess.run([sys.executable, "-P", "-s", "-m", "agentic_director", "claude-hook"], input=event,
                             capture_output=True, text=True, env=env, cwd=ROOT, check=True).stdout
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"]

    def test_symlinked_log_file_is_not_followed(self):
        target = self.dir / "target.txt"
        target.write_text("")
        log = self.dir / "link.jsonl"
        log.symlink_to(target)
        self.assertEqual(self.decision("git push -f", log), "ask")
        self.assertEqual(target.read_text(), "")

    def test_log_failure_keeps_the_decision(self):
        self.assertEqual(self.decision("git push -f", "/dev/full"), "ask")

    def test_existing_owned_log_becomes_private(self):
        folder = self.dir / "state"
        folder.mkdir(mode=0o700)
        log = folder / "log.jsonl"
        log.write_text("old\n")
        log.chmod(0o644)
        self.decision("git status", log)
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)

    def test_cd_target_stays_out_of_the_log(self):
        log = self.dir / "state" / "log.jsonl"
        self.decision("cd /elsewhere-marker && git status", log)
        self.assertNotIn("elsewhere-marker", log.read_text())
        self.assertNotIn("/w/a", log.read_text())

    def test_fifo_log_is_refused(self):
        log = self.dir / "fifo.jsonl"
        os.mkfifo(log)
        self.assertEqual(self.decision("git push -f", log), "ask")

    def test_hard_linked_log_is_refused(self):
        target = self.dir / "other.txt"
        target.write_text("keep\n")
        target.chmod(0o644)
        log = self.dir / "hard.jsonl"
        os.link(target, log)
        self.assertEqual(self.decision("git push -f", log), "ask")
        self.assertEqual(target.read_text(), "keep\n")
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
