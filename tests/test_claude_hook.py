import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentic_watchdog.adapters.claude_hook import handle
from agentic_watchdog.policy import load_policy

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
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AGENTIC_WATCHDOG_CONFIG": str(self.dir / "p.toml"),
               "AGENTIC_WATCHDOG_LOG": str(log)}
        for command, decision in (("git status", "allow"), ("git push -f", "ask")):
            event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/w/a"})
            out = subprocess.run([sys.executable, "-m", "agentic_watchdog.adapters.claude_hook"], input=event,
                                 capture_output=True, text=True, env=env, cwd=ROOT, check=True).stdout
            self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], decision)
        self.assertEqual(len(log.read_text().splitlines()), 2)
        env["AGENTIC_WATCHDOG_CONFIG"] = str(self.dir / "missing.toml")
        out = subprocess.run([sys.executable, "-m", "agentic_watchdog.adapters.claude_hook"], input="{}",
                             capture_output=True, text=True, env=env, cwd=ROOT, check=True).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")


if __name__ == "__main__":
    unittest.main()
