import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from scripts.check_references import documents, find_problems, wrapper_problems

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_references.py"
WRAPPER = "---\nname: {name}\n---\n\nYour role brief is **`{path}`**.\n"
NONE = "FLOW sections: none.\n\n"
FILES = {
    "core/FLOW.md": "# Agent flow\n\n## Configuration levels\n",
    "CLAUDE.md": "",
    "AGENTS.md": "",
    "README.md": "",
    ".agentic/profile.md": "",
    "core/flow/gates.md": "## Gates\n",
    "core/roles/architect.md": NONE + "See `core/FLOW.md` and FLOW **Configuration levels**.\n",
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
            [sys.executable, str(SCRIPT), "--root", str(self.root)], capture_output=True, text=True, timeout=30,
            check=False,
        )

    def test_clean_tree_passes(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.strip().endswith("ok"))

    def test_broken_path_fails(self):
        self.write("core/roles/architect.md", NONE + "See `core/roles/missing.md`.\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING path", r.stdout)
        self.assertIn("core/roles/missing.md", r.stdout)

    def test_broken_section_fails(self):
        self.write("core/roles/architect.md", NONE + "FLOW **No Such Section**\n")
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
        self.write("core/roles/principal.md", "FLOW sections: all.\n")
        self.write("core/roles/director.md", "FLOW sections: all.\n")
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

    def role_fails(self, text, message):
        self.write("core/roles/architect.md", text)
        r = self.run_check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(message, r.stdout)

    def test_unlisted_citation_fails(self):
        for cite in ("FLOW **Gates**", "Gate 5", "the **Gates** rule", "stray ** and FLOW **Gates**"):
            with self.subTest(cite=cite):
                self.role_fails(NONE + cite + "\n", "does not list core/flow/gates.md")

    def test_index_citation_and_all_pass(self):
        for text in (NONE + "FLOW **Configuration levels**\n", "FLOW sections: all.\n\nFLOW **Gates**, Gate 5.\n",
                     "FLOW sections: `core/flow/gates.md`.\n\nGate 5.\n"):
            with self.subTest(text=text):
                self.write("core/roles/architect.md", text)
                r = self.run_check()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_sections_line_must_appear_once(self):
        for text in ("Nothing.\n", NONE + "FLOW sections: all.\n", "FLOW sections: `core/roles/architect.md`.\n"):
            with self.subTest(text=text):
                self.role_fails(text, "needs exactly one FLOW sections line")

    def test_heading_resolves_from_section_file(self):
        self.write("AGENTS.md", "FLOW **Gates**\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_gate_citation_without_gates_heading_fails(self):
        (self.root / "core/flow/gates.md").unlink()
        self.role_fails(NONE + "Gate 5\n", "no Gates heading exists")

    def test_unreadable_section_file_fails(self):
        (self.root / "core/flow/gates.md").write_bytes(b"\xff")
        self.role_fails(NONE, "core/flow/gates.md: unreadable document")


class ConsumerReferencesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.consumer = self.base / "consumer"
        self.upstream = self.base / "upstream"
        for name, text in FILES.items():
            owner = self.upstream if name.startswith("core/") else self.consumer
            self.write(owner, name, text.replace("`core/", "`.agentic/upstream/core/") if owner == self.consumer else text)
        self.activation = self.consumer / ".agentic/upstream"
        self.activation.symlink_to(self.upstream, target_is_directory=True)
        self.wrapper = self.consumer / ".claude/agents/architect.md"
        self.role = self.upstream / "core/roles/architect.md"

    def write(self, owner, name, text):
        path = owner / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_check(self, upstream="upstream"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", "consumer", "--upstream-root", upstream],
            cwd=self.base, capture_output=True, text=True, timeout=30, check=False,
        )

    def assert_failure(self, message):
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_separate_tree_cli_and_helpers_pass(self):
        self.assertFalse((self.consumer / "core").exists())
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "reference check: 8 files, ok\n")
        self.assertEqual(result.stderr, "")
        self.assertEqual(find_problems(self.consumer, self.upstream), [])
        self.assertEqual(wrapper_problems(self.consumer, self.wrapper, self.upstream), [])
        self.assertEqual(documents(self.consumer, self.upstream), list(FILES))
        self.assertEqual(find_problems(self.consumer, self.activation), [])

    def test_representative_repository_wrapper_passes(self):
        text = (SCRIPT.parent.parent / ".claude/agents/architect.md").read_text(encoding="utf-8")
        self.wrapper.write_text(text.replace("`core/", "`.agentic/upstream/core/"), encoding="utf-8")
        self.write(self.upstream, "core/FLOW.md", "# Agent flow\n\n## Configuration levels\n\n## Gates\n")
        self.write(self.consumer, ".agentic/agentic.toml", 'languages = ["python"]\n')
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_activation_fails(self):
        self.activation.unlink()
        self.assert_failure("invalid activation or upstream root")

    def test_broken_activation_fails(self):
        self.activation.unlink()
        self.activation.symlink_to(self.base / "missing")
        self.assert_failure("invalid activation or upstream root")

    def test_wrong_activation_fails(self):
        other = self.base / "other"
        other.mkdir()
        self.activation.unlink()
        self.activation.symlink_to(other)
        self.assert_failure("activation does not match --upstream-root")

    def test_missing_selected_upstream_fails(self):
        result = self.run_check("missing")
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid activation or upstream root", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_selected_file_fails(self):
        self.write(self.base, "file", "")
        self.activation.unlink()
        self.activation.symlink_to(self.base / "file")
        result = self.run_check("file")
        self.assertEqual(result.returncode, 1)
        self.assertIn("activation does not match --upstream-root", result.stdout)

    def test_missing_upstream_flow_fails_despite_consumer_flow(self):
        (self.upstream / "core/FLOW.md").unlink()
        self.write(self.consumer, "core/FLOW.md", "# Consumer flow\n\n## Gates\n")
        self.assert_failure("MISSING file core/FLOW.md")

    def test_unreadable_upstream_flow_fails(self):
        (self.upstream / "core/FLOW.md").write_bytes(b"\xff")
        self.assert_failure("core/FLOW.md: unreadable document: UnicodeDecodeError")

    def test_missing_upstream_role_fails(self):
        self.role.unlink()
        self.assert_failure("wrapper without role .claude/agents/architect.md")

    def test_missing_upstream_roles_folder_fails(self):
        self.role.unlink()
        self.role.parent.rmdir()
        self.assert_failure("MISSING file core/roles")

    def test_heading_comes_from_upstream_not_consumer(self):
        self.write(self.consumer, "core/FLOW.md", "# Consumer flow\n\n## Consumer only\n")
        self.write(self.consumer, "AGENTS.md", "FLOW **Consumer only**\n")
        self.assert_failure("MISSING section AGENTS.md 'Consumer only'")

    def test_role_list_uses_upstream_sections(self):
        self.role.write_text("FLOW sections: none.\n\nGate 5.\n", encoding="utf-8")
        self.write(self.consumer, "core/flow/gates.md", "## Gates\n")
        self.assert_failure("does not list core/flow/gates.md")
        self.role.write_text("FLOW sections: `core/flow/gates.md`.\n\nGate 5.\n", encoding="utf-8")
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_consumer_local_core_reference_has_no_fallback(self):
        self.write(self.consumer, "AGENTS.md", "Read `core/FLOW.md`.\n")
        self.assertFalse((self.consumer / "core").exists())
        self.assert_failure("MISSING path AGENTS.md core/FLOW.md")

    def test_upstream_internal_path_uses_upstream_root(self):
        self.write(self.upstream, "README.md", "")
        self.role.write_text(NONE + "Read `core/FLOW.md` and `.agentic/profile.md` and `README.md`.\n", encoding="utf-8")
        self.write(self.upstream, ".agentic/profile.md", "")
        (self.consumer / "README.md").write_text("FLOW **Gates**\n", encoding="utf-8")
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (self.upstream / ".agentic/profile.md").unlink()
        self.assert_failure("MISSING path core/roles/architect.md .agentic/profile.md")

    def test_shared_language_document_uses_upstream_root(self):
        self.write(self.upstream, "core/languages/python.md", "Read `core/FLOW.md`. FLOW **Gates**.\n")
        self.assertFalse((self.consumer / "core").exists())
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("9 files, ok", result.stdout)

    def test_wrong_wrapper_role_fails(self):
        self.wrapper.write_text(WRAPPER.format(name="architect", path=".agentic/upstream/core/roles/reviewer.md"), encoding="utf-8")
        self.assert_failure("does not name core/roles/architect.md alone")

    def test_overlay_only_role_fails(self):
        self.write(self.consumer, ".agentic/roles/architect.md", "")
        self.wrapper.write_text(WRAPPER.format(name="architect", path=".agentic/roles/architect.md"), encoding="utf-8")
        self.assert_failure("does not name core/roles/architect.md alone")

    def test_matching_consumer_role_is_not_upstream_role(self):
        self.write(self.consumer, "core/roles/architect.md", "")
        self.wrapper.write_text(WRAPPER.format(name="architect", path="core/roles/architect.md"), encoding="utf-8")
        self.assert_failure("shared role reference does not resolve to selected upstream role")

    def test_unrelated_tree_with_matching_role_is_rejected(self):
        self.write(self.consumer, "other/core/roles/architect.md", "")
        self.wrapper.write_text(WRAPPER.format(name="architect", path="other/core/roles/architect.md"), encoding="utf-8")
        self.assert_failure("shared role reference does not resolve to selected upstream role")

    def test_valid_and_wrong_matching_references_fail(self):
        self.write(self.consumer, "core/roles/architect.md", "")
        base = self.wrapper.read_text(encoding="utf-8")
        for suffix in (".", ", then continue.", ").", "`**."):
            with self.subTest(suffix=suffix):
                self.wrapper.write_text(base + f"Also read core/roles/architect.md{suffix}\n", encoding="utf-8")
                self.assert_failure("shared role reference does not resolve to selected upstream role")

    def test_selected_role_reference_with_sentence_period_passes(self):
        self.wrapper.write_text(
            "---\nname: architect\n---\n\nRead .agentic/upstream/core/roles/architect.md.\n",
            encoding="utf-8",
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("8 files, ok", result.stdout)

    def test_valid_upstream_does_not_mask_wrong_alternate_role_paths(self):
        self.write(self.consumer, "other/core/roles/architect.md", "")
        base = self.wrapper.read_text(encoding="utf-8")
        for path in ("other/core/roles//architect.md", "other/core/roles/./architect.md"):
            with self.subTest(path=path):
                self.wrapper.write_text(base + f"Also read `{path}`.\n", encoding="utf-8")
                self.assert_failure("shared role reference does not resolve to selected upstream role")

    def test_selected_upstream_alternate_role_paths_pass(self):
        base = self.wrapper.read_text(encoding="utf-8")
        for path in (".agentic/upstream/core/roles//architect.md", ".agentic/upstream/core/roles/./architect.md"):
            with self.subTest(path=path):
                self.wrapper.write_text(base + f"Also read `{path}`.\n", encoding="utf-8")
                result = self.run_check()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("8 files, ok", result.stdout)

    def test_removed_wrapper_fails(self):
        self.wrapper.unlink()
        self.assert_failure("no wrapper in .claude/agents")

    def test_symlinked_wrapper_fails(self):
        self.wrapper.rename(self.consumer / "wrapper.md")
        self.wrapper.symlink_to(self.consumer / "wrapper.md")
        self.assert_failure("wrapper is not a regular file")

    def test_symlinked_role_file_fails(self):
        self.role.rename(self.upstream / "architect.md")
        self.role.symlink_to(self.upstream / "architect.md")
        self.assert_failure("role file is a symlink")

    def test_symlinked_inner_core_folder_fails(self):
        (self.upstream / "core").rename(self.upstream / "real-core")
        (self.upstream / "core").symlink_to("real-core")
        self.assert_failure("core: folder is a symlink")

    def test_symlinked_inner_roles_folder_fails(self):
        self.role.parent.rename(self.upstream / "real-roles")
        (self.upstream / "core/roles").symlink_to("../real-roles")
        self.assert_failure("core/roles: folder is a symlink")

    def test_symlinked_consumer_agents_folder_fails(self):
        self.wrapper.parent.rename(self.consumer / "real-agents")
        (self.consumer / ".claude/agents").symlink_to("../real-agents")
        self.assert_failure(".claude/agents: folder is a symlink")

    def test_duplicate_name_and_unreadable_wrapper_fail(self):
        self.wrapper.write_text(
            "---\nname: architect\nname: other\n---\n\n`.agentic/upstream/core/roles/architect.md`\n",
            encoding="utf-8",
        )
        self.assert_failure("name field is not architect")
        self.wrapper.write_bytes(b"\xff")
        self.assert_failure("unreadable wrapper: UnicodeDecodeError")
