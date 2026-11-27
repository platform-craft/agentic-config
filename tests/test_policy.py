import datetime as dt
import tempfile
import unittest
from pathlib import Path

from agentic_watchdog.policy import PolicyError, load_policy
from watchdog import BASE_FORBIDDEN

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

    def test_defaults_keep_base_forbidden_first(self):
        p = self.load('extra_forbidden = ["gh\\\\s+release"]')
        self.assertEqual(p.forbidden[: len(BASE_FORBIDDEN)], tuple(BASE_FORBIDDEN))
        self.assertEqual(p.forbidden[-1], "gh\\s+release")
        self.assertEqual((p.mode, p.hung_minutes, p.max_unpublished_lines), ("denylist", 25, 700))

    def test_project_keys(self):
        p = self.load('mode = "allowlist"\nallow = [["git", "status"]]\nhung_minutes = 10\n'
                      'max_unpublished_lines = 0\nunpublished_check_seconds = 60\n'
                      'unpublished_exclude = ["*.lock"]')
        self.assertTrue(p.allowed(["git", "status", "--short"]))
        self.assertFalse(p.allowed(["git", "push"]))
        self.assertEqual((p.hung_minutes, p.max_unpublished_lines, p.unpublished_check_seconds),
                         (10, 0, 60))
        self.assertEqual(p.unpublished_exclude, ("*.lock",))

    def test_deny_and_worktrees(self):
        p = self.load('deny = [["gh", "release"]]\n[[target]]\nlabel = "A"\ndirectory = "/w/a/sub"\n'
                      'worktree = "/w/a"\n[[target]]\nlabel = "B"\ndirectory = "/w/b"')
        self.assertTrue(p.denied(["gh", "release", "create"]))
        self.assertFalse(p.denied(["gh", "pr"]))
        self.assertEqual((p.worktree_for("A"), p.worktree_for("B"), p.worktree_for("C")),
                         ("/w/a", "/w/b", None))

    def test_rejects_bad_project(self):
        for text in ('mode = "yolo"', 'extra_forbidden = ["("]', 'allow = [[]]', 'deny = ["gh"]',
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


if __name__ == "__main__":
    unittest.main()
