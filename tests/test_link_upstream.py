import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "link_upstream.sh"


class LinkUpstreamTests(unittest.TestCase):
    SKILL_ROOTS = (".claude/skills", ".agents/skills", ".opencode/skills")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="link upstream ")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "repo root"
        self.target = base / "pinned tree"
        self.other = base / "other tree"
        for folder in (self.root, self.target, self.other):
            folder.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["GIT_CEILING_DIRECTORIES"] = str(base)
        subprocess.run(
            ["git", "init", "-q", str(self.root)],
            check=True,
            env=self.env,
            timeout=30,
        )
        self.link = self.root / ".agentic" / "upstream"

    def run_script(self, *args, cwd=None, env=None):
        argv = list(args) if args else [str(self.target)]
        return subprocess.run(
            ["sh", str(SCRIPT), *argv],
            cwd=cwd or self.root,
            env=env or self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def curated_source(self):
        skill = self.target / ".rulesync" / "skills" / ".curated" / "herdr-core"
        skill.mkdir(parents=True, exist_ok=True)
        (skill / "SKILL.md").write_text("curated skill\n", encoding="utf-8")
        return str(skill)

    def skill_links(self):
        return [self.root / root / "herdr-core" for root in self.SKILL_ROOTS]

    def test_creates_link_in_fresh_repository(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.readlink(self.link), str(self.target))

    def test_links_at_root_from_subfolder(self):
        sub = self.root / "a" / "b c"
        sub.mkdir(parents=True)
        self.assertEqual(self.run_script(cwd=sub).returncode, 0)
        self.assertEqual(os.readlink(self.link), str(self.target))
        self.assertFalse((sub / ".agentic").exists())

    def test_correct_link_is_not_rewritten(self):
        self.run_script()
        before = os.lstat(self.link)
        result = self.run_script()
        after = os.lstat(self.link)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            (before.st_ino, before.st_mtime_ns),
            (after.st_ino, after.st_mtime_ns),
        )

    def test_link_to_another_folder_is_replaced(self):
        self.link.parent.mkdir()
        self.link.symlink_to(self.other)
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(os.readlink(self.link), str(self.target))

    def test_dangling_link_is_replaced(self):
        self.link.parent.mkdir()
        self.link.symlink_to(self.root / "gone")
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(os.readlink(self.link), str(self.target))

    def test_real_folder_is_left_alone(self):
        self.link.mkdir(parents=True)
        (self.link / "keep.txt").write_text("mine")
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentic-config:", result.stderr)
        self.assertFalse(self.link.is_symlink())
        self.assertEqual([p.name for p in self.link.iterdir()], ["keep.txt"])

    def test_regular_file_is_left_alone(self):
        self.link.parent.mkdir()
        self.link.write_text("mine")
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual(self.link.read_text(), "mine")

    def test_agentic_as_regular_file_is_left_alone(self):
        (self.root / ".agentic").write_text("mine")
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual((self.root / ".agentic").read_text(), "mine")

    def test_outside_repository_writes_nothing(self):
        plain = self.root.parent / "plain dir"
        plain.mkdir()
        result = self.run_script(cwd=plain)
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual(list(plain.iterdir()), [])

    def test_linked_agentic_folder_is_left_alone(self):
        (self.root / ".agentic").symlink_to(self.other)
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual(list(self.other.iterdir()), [])

    def test_bad_arguments_exit_2_and_write_nothing(self):
        for bad in [
            ("relative/path",),
            (str(self.root / "missing"),),
            (str(self.target), "extra"),
        ]:
            result = self.run_script(*bad)
            self.assertEqual(result.returncode, 2, bad)
            self.assertIn("usage", result.stderr)
        result = subprocess.run(
            ["sh", str(SCRIPT)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / ".agentic").exists())

    def test_second_entry_is_idempotent_for_all_skill_roots(self):
        src = self.curated_source()
        first = self.run_script()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = [(link, os.lstat(link)) for link in self.skill_links()]
        second = self.run_script()
        self.assertEqual(second.returncode, 0, second.stderr)
        for link, stat in before:
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link), src)
            after = os.lstat(link)
            self.assertEqual(
                (stat.st_ino, stat.st_mtime_ns),
                (after.st_ino, after.st_mtime_ns),
            )

    def test_stale_skill_links_are_refreshed_in_all_roots(self):
        src = self.curated_source()
        for link in self.skill_links():
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(self.other)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        for link in self.skill_links():
            self.assertEqual(os.readlink(link), src)

    def test_consumer_owned_skill_wins_in_all_roots(self):
        self.curated_source()
        for link in self.skill_links():
            link.mkdir(parents=True)
            (link / "keep.txt").write_text("mine", encoding="utf-8")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agentic-config:", result.stderr)
        for link in self.skill_links():
            self.assertFalse(link.is_symlink())
            self.assertEqual([p.name for p in link.iterdir()], ["keep.txt"])

    def test_symlinked_harness_dir_is_skipped(self):
        src = self.curated_source()
        external = self.other / "external"
        external.mkdir()
        (self.root / ".opencode").symlink_to(external)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agentic-config:", result.stderr)
        self.assertFalse((external / "skills").exists())
        self.assertEqual(list(external.iterdir()), [])
        for link in self.skill_links():
            if ".opencode" in link.parts:
                self.assertFalse(link.exists())
            else:
                self.assertEqual(os.readlink(link), src)

    def test_symlinked_skills_folder_is_skipped(self):
        src = self.curated_source()
        external = self.other / "external skills"
        external.mkdir()
        harness = self.root / ".opencode"
        harness.mkdir()
        (harness / "skills").symlink_to(external)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual(list(external.iterdir()), [])
        for link in self.skill_links():
            if ".opencode" in link.parts:
                self.assertFalse(os.path.lexists(link))
            else:
                self.assertEqual(os.readlink(link), src)


if __name__ == "__main__":
    unittest.main()
