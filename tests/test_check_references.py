import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_references.py"
FILES = {
    "core/FLOW.md": "# Agent flow\n\n## Gates\n",
    "CLAUDE.md": "",
    "AGENTS.md": "",
    "README.md": "",
    ".agentic/profile.md": "",
    "core/roles/architect.md": "See `core/FLOW.md` and FLOW **Gates**.\n",
    ".claude/agents/architect.md": "",
}


class CheckReferencesTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        for name, text in FILES.items():
            self.write(name, text)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_check(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True, timeout=30
        )

    def test_clean_tree_passes(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.strip().endswith("ok"))

    def test_broken_path_fails(self):
        self.write("core/roles/architect.md", "See `core/roles/missing.md`.\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING path", r.stdout)
        self.assertIn("core/roles/missing.md", r.stdout)

    def test_broken_section_fails(self):
        self.write("core/roles/architect.md", "FLOW **No Such Section**\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING section", r.stdout)

    def test_wrapper_without_role_fails(self):
        self.write(".claude/agents/ghost.md", "")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("wrapper without role", r.stdout)

    def test_missing_fixed_file_fails(self):
        (self.root / "AGENTS.md").unlink()
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING file AGENTS.md", r.stderr)

    def test_missing_flow_fails_alone(self):
        (self.root / "core/FLOW.md").unlink()
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING file core/FLOW.md", r.stderr)
        self.assertEqual(r.stdout, "")
