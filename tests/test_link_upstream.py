import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "link_upstream.sh"


class LinkUpstreamTests(unittest.TestCase):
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
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, env=self.env, timeout=30)
        self.link = self.root / ".agentic" / "upstream"

    def run_script(self, *args, cwd=None, env=None):
        argv = list(args) if args else [str(self.target)]
        return subprocess.run(["sh", str(SCRIPT), *argv], cwd=cwd or self.root, env=env or self.env,
                              capture_output=True, text=True, timeout=30, check=False)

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
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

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
        for bad in [("relative/path",), (str(self.root / "missing"),), (str(self.target), "extra")]:
            result = self.run_script(*bad)
            self.assertEqual(result.returncode, 2, bad)
            self.assertIn("usage", result.stderr)
        result = subprocess.run(["sh", str(SCRIPT)], cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / ".agentic").exists())


if __name__ == "__main__":
    unittest.main()
