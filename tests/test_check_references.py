import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_references.py"
WRAPPER = "---\nname: {name}\n---\n\nYour role brief is **`{path}`**.\n"
FILES = {
    "core/FLOW.md": "# Agent flow\n\n## Gates\n",
    "CLAUDE.md": "",
    "AGENTS.md": "",
    "README.md": "",
    ".agentic/profile.md": "",
    "core/roles/architect.md": "See `core/FLOW.md` and FLOW **Gates**.\n",
    ".claude/agents/architect.md": WRAPPER.format(name="architect", path="core/roles/architect.md"),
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

    def test_wrapper_pointing_at_other_role_fails(self):
        self.write("core/roles/reviewer-light.md", "")
        self.write(".claude/agents/reviewer-light.md", WRAPPER.format(name="reviewer-light", path="core/roles/reviewer.md"))
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not name core/roles/reviewer-light.md alone", r.stdout)

    def test_wrapper_name_mismatch_fails(self):
        self.write(".claude/agents/architect.md", WRAPPER.format(name="other", path="core/roles/architect.md"))
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("name field is not architect", r.stdout)

    def wrapper_fails(self, text, message, name="architect"):
        self.write(f".claude/agents/{name}.md", text)
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn(message, r.stdout)

    def test_wrapper_naming_own_and_other_role_fails(self):
        text = WRAPPER.format(name="architect", path="core/roles/architect.md") + "Also `core/roles/reviewer.md`.\n"
        self.wrapper_fails(text, "alone")

    def test_wrapper_unbackticked_other_role_fails(self):
        text = WRAPPER.format(name="architect", path="core/roles/architect.md") + "Read core/roles/reviewer.md\n"
        self.wrapper_fails(text, "alone")

    def test_wrapper_overlay_of_other_role_fails(self):
        text = WRAPPER.format(name="architect", path="core/roles/architect.md") + "`.agentic/roles/reviewer.md`\n"
        self.wrapper_fails(text, "alone")

    def test_wrapper_own_role_only_in_frontmatter_fails(self):
        self.wrapper_fails("---\nname: architect\ndescription: core/roles/architect.md\n---\n\nNothing.\n", "alone")

    def test_wrapper_duplicate_name_fails(self):
        text = "---\nname: architect\nname: other\n---\n\n`core/roles/architect.md`\n"
        self.wrapper_fails(text, "name field is not architect")

    def test_wrapper_without_frontmatter_fails(self):
        self.wrapper_fails("name: architect\n`core/roles/architect.md`\n", "no frontmatter")

    def test_symlinked_wrapper_fails(self):
        (self.root / "docs").mkdir()
        target = self.root / "docs/w.md"
        target.write_text(WRAPPER.format(name="architect", path="core/roles/architect.md"), encoding="utf-8")
        wrapper = self.root / ".claude/agents/architect.md"
        wrapper.unlink()
        wrapper.symlink_to(target)
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a regular file", r.stdout)

    def test_symlinked_role_file_fails(self):
        self.write("core/roles/other.md", "")
        (self.root / "core/roles/reviewer.md").symlink_to("other.md")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("role file is a symlink", r.stdout)

    def test_other_role_spellings_fail(self):
        base = WRAPPER.format(name="architect", path="core/roles/architect.md")
        for extra in ("`core/roles//reviewer.md`", "`core/roles/./reviewer.md`", "roles/reviewer.md under core",
                      "`core/roles/reviewer.MD`", "`core/roles/reviewer.v2.md`"):
            with self.subTest(extra=extra):
                self.wrapper_fails(base + extra + "\n", "alone")

    def test_overlay_only_own_reference_fails(self):
        text = "---\nname: architect\n---\n\nRead `.agentic/roles/architect.local.md`.\n"
        self.wrapper_fails(text, "alone")

    def test_looser_second_name_key_fails(self):
        for extra in ('"name": other', " name: other", "\tNAME : other"):
            with self.subTest(extra=extra):
                text = f"---\nname: architect\n{extra}\n---\n\n`core/roles/architect.md`\n"
                self.wrapper_fails(text, "name field is not architect")

    def test_whitespace_heavy_frontmatter_is_checked_quickly(self):
        text = "---\nname: architect\n" + "\n" * 40000 + "---\n\n`core/roles/architect.md`\n"
        self.write(".claude/agents/architect.md", text)
        start = time.monotonic()
        r = self.run_check()
        self.assertLess(time.monotonic() - start, 1, r.stdout + r.stderr)

    def test_symlinked_parent_folders_fail(self):
        for folder in (".claude", "core"):
            with self.subTest(folder=folder):
                self.setUp()
                (self.root / folder).rename(self.root / "real")
                (self.root / folder).symlink_to("real")
                r = self.run_check()
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"{folder}: folder is a symlink", r.stdout)

    def test_symlinked_agents_folder_fails(self):
        (self.root / ".claude/agents").rename(self.root / "agents-real")
        (self.root / ".claude/agents").symlink_to("../agents-real")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("folder is a symlink", r.stdout)

    def test_unreadable_wrapper_is_reported_and_check_continues(self):
        (self.root / ".claude/agents/architect.md").write_bytes(b"\xff\xfe")
        self.write(".claude/agents/ghost.md", "")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("unreadable", r.stdout)
        self.assertIn("wrapper without role .claude/agents/ghost.md", r.stdout)

    def test_removed_wrapper_fails(self):
        (self.root / ".claude/agents/architect.md").unlink()
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no wrapper in .claude/agents", r.stdout)

    def test_principal_and_director_need_no_wrapper(self):
        self.write("core/roles/principal.md", "")
        self.write("core/roles/director.md", "")
        self.assertEqual(self.run_check().returncode, 0)

    def test_consumer_upstream_path_passes(self):
        self.write(".agentic/upstream/core/roles/architect.md", "")
        self.write(".claude/agents/architect.md", WRAPPER.format(name="architect", path=".agentic/upstream/core/roles/architect.md"))
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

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
