import datetime as dt
import tempfile
import unittest
from pathlib import Path

from agentic_watchdog.policy import PolicyError, load_policy
from agentic_watchdog.engine import ONCE, STOP, decide

TODAY = dt.date(2026, 11, 27)
GRANT = """
[[grant]]
id = "proof-reruns"
approved_by = "user"
user_words = "Allow proof reruns"
directory = "/work/impl_*"
argv = ["./proof.sh"]
{end}
"""


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name: str, text: str) -> Path:
        path = Path(self.dir.name) / name
        path.write_text(text)
        return path

    def load(self, project: str = "", grants: str | None = None):
        g = self.write("grants.toml", grants) if grants is not None else None
        return load_policy(self.write("project.toml", project), g, today=TODAY)

    def test_defaults_and_extra_forbidden(self):
        p = self.load('extra_forbidden = ["^gh release"]')
        self.assertEqual(p.forbidden, ("^gh release",))
        self.assertEqual((p.mode, p.max_unpublished_lines), ("denylist", 700))

    def test_project_keys(self):
        p = self.load('mode = "allowlist"\nallow = [["git", "status"]]\n'
                      'max_unpublished_lines = 0\nunpublished_check_seconds = 60\n'
                      'unpublished_exclude = ["*.lock"]')
        self.assertEqual(p.allow, (("git", "status"),))
        self.assertEqual((p.max_unpublished_lines, p.unpublished_check_seconds), (0, 60))
        self.assertEqual(p.unpublished_exclude, ("*.lock",))

    def test_unpublished_exclude_must_be_a_list_of_strings(self):
        for bad in ('"*.lock"', '[1]'):
            with self.assertRaises(PolicyError):
                self.load(f"unpublished_exclude = {bad}")

    def test_deny_and_worktrees(self):
        p = self.load('deny = ["^gh release"]\nallowed_dirs = ["/scratch"]\n[[target]]\nlabel = "A"\ndirectory = "/w/a/sub"\n'
                      'worktree = "/w/a"\n[[target]]\nlabel = "B"\ndirectory = "/w/b"')
        self.assertEqual((p.deny, p.allowed_dirs), (("^gh release",), ("/scratch",)))
        self.assertEqual((p.worktree_for("A"), p.worktree_for("B"), p.worktree_for("C")),
                         ("/w/a", "/w/b", None))

    def test_rejects_bad_project(self):
        for text in ('mode = "yolo"', 'extra_forbidden = ["("]', 'allow = [[]]', 'deny = ["("]', 'allowed_dirs = ["rel"]',
                     '[[grant]]\nid = "x"', '[[target]]\nlabel = "A"'):
            with self.subTest(text=text), self.assertRaises(PolicyError):
                self.load(text)

    def test_grant_matches_directory_and_prefix(self):
        p = self.load(grants=GRANT.format(end='until = "task-close"'))
        g = p.grant_for("/work/impl_a", ["./proof.sh", "--rerun"])
        self.assertEqual(g.user_words, "Allow proof reruns")
        self.assertIsNone(p.grant_for("/work/other", ["./proof.sh"]))
        self.assertIsNone(p.grant_for("/work/impl_a", ["./other.sh"]))

    def test_expired_grant_is_dropped(self):
        p = self.load(grants=GRANT.format(end="expires = 2026-11-26"))
        self.assertEqual((p.grants, p.dropped), ((), ("proof-reruns",)))
        p = self.load(grants=GRANT.format(end='expires = "2026-11-27"'))
        self.assertEqual(len(p.grants), 1)

    def test_grant_provenance_is_mandatory(self):
        bad = [
            GRANT.format(end='until = "task-close"').replace('"user"', '"director"'),
            GRANT.format(end='until = "task-close"').replace('"Allow proof reruns"', '" "'),
            GRANT.format(end=""),
            GRANT.format(end='until = "forever"'),
            GRANT.format(end='expires = 2026-12-01\nuntil = "task-close"'),
            GRANT.format(end='until = "task-close"').replace('["./proof.sh"]', "[]"),
            GRANT.format(end='until = "task-close"') * 2,
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(PolicyError):
                self.load(grants=text)


    def test_engine_reads_policy(self):
        p = self.load('deny = ["^gh release"]\nextra_forbidden = ["^curl "]\n[[target]]\nlabel = "A"\ndirectory = "/work/impl_a"',
                      GRANT.format(end='until = "task-close"').replace('["./proof.sh"]', '["curl", "localhost"]'))
        def bash(cmd):
            return decide({"harness": "claude", "label": "A", "cwd": "/work/impl_a", "root": "/work/impl_a",
                           "tool": "bash", "command": cmd}, p)[:2]
        self.assertEqual(bash("gh release create v1"), ("deny", "denied"))
        self.assertEqual(bash("curl example.com"), (STOP, "forbidden"))
        self.assertEqual(bash("curl localhost && git status"), (ONCE, "grant"))
        self.assertEqual(bash("git push origin main"), (STOP, "forbidden"))


if __name__ == "__main__":
    unittest.main()
