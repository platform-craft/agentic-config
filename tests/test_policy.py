import datetime as dt
import re
import tempfile
import tomllib
import unittest
from pathlib import Path

from agentic_director.engine import ONCE, STOP, decide
from agentic_director.policy import PolicyError, load_policy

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
        self.assertEqual(p.mode, "denylist")

    def test_docs_extra_forbidden_recipe(self):
        text = (Path(__file__).resolve().parent.parent / "docs" / "usage.md").read_text(encoding="utf-8")
        line = next(candidate for candidate in text.splitlines() if candidate.startswith("extra_forbidden = ["))
        pattern = tomllib.loads(line)["extra_forbidden"][0]
        rx = re.compile(pattern)
        for cmd in (
            "./gradlew check -Msha256",
            "./gradlew check -M=sha256",
            "./gradlew check -M sha256",
            "./gradlew check --M sha256",
            "./gradlew check --M=sha256",
            "./gradlew check -write-locks",
            "./gradlew check --write-locks",
            "./gradlew check -update-locks a:b",
            "./gradlew check --update-locks a:b",
            "./gradlew check -write-verification-metadata sha256",
            "./gradlew check --write-verification-metadata sha256",
            "./gradlew check -F off",
            "./gradlew check --F off",
            "./gradlew check -Foff",
            "./gradlew check -dependency-verification off",
            "./gradlew check --dependency-verification=off",
        ):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(rx.search(cmd))
        for cmd in (
            "./gradlew check",
            "./gradlew build -x test",
            "./gradlew :app:test -i",
            "./gradlew check --tests com.x.Foo-Method",
            "./gradlew check -PmyFlag=1",
            "./gradlew check -m",
            "./gradlew check --offline",
            "./gradlew check -Dorg.gradle.x=1",
        ):
            with self.subTest(cmd=cmd):
                self.assertIsNone(rx.search(cmd))
        project = "extra_forbidden = [" + chr(39) + pattern + chr(39) + "]"
        self.assertEqual(self.load(project).forbidden, (pattern,))

    def test_project_keys(self):
        p = self.load('mode = "allowlist"\nallow = [["git", "status"]]\n')
        self.assertEqual(p.allow, (("git", "status"),))

    def test_deny_and_worktrees(self):
        p = self.load('deny = ["^gh release"]\nallowed_dirs = ["/scratch"]\n[[target]]\nlabel = "A"\ndirectory = "/w/a/sub"\n'
                      'worktree = "/w/a"\n[[target]]\nlabel = "B"\ndirectory = "/w/b"')
        self.assertEqual((p.deny, p.allowed_dirs), (("^gh release",), ("/scratch",)))
        self.assertEqual((p.worktree_for("A"), p.worktree_for("B"), p.worktree_for("C")),
                         ("/w/a", "/w/b", None))

    def test_rejects_bad_project(self):
        for text in ('mode = "yolo"', 'extra_forbidden = ["("]', "allow = [[]]", 'deny = ["("]', 'allowed_dirs = ["rel"]',
                     '[[grant]]\nid = "x"', '[[target]]\nlabel = "A"',
                     '[[target]]\nlabel = "A"\ndirectory = "rel"',
                     '[[target]]\nlabel = "A"\ndirectory = "/w/a"\nworktree = ""'):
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
