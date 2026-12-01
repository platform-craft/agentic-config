import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_voice.py"
GLOSSARY = "| Term | Meaning |\n|---|---|\n| layer | One source of watchdog policy. |\n"


def words(n: int) -> str:
    """A sentence of exactly n words, with a capital start and a full stop."""
    return " ".join(["Word"] + ["word"] * (n - 1)) + "."


class CheckVoiceTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        (self.root / "scripts").mkdir()
        self.script = self.root / "scripts" / "check_voice.py"
        shutil.copy(SCRIPT, self.script)
        (self.root / ".agentic").mkdir()
        self.write("core/FLOW.md", "# Agent flow\n\nThe principal reads the brief.\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_check(self, *paths, root=None):
        return subprocess.run(
            [sys.executable, str(self.script), "--root", str(root or self.root), *paths],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=self.root,
            check=False,
        )

    def assert_clean(self, *paths):
        r = self.run_check(*paths)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.strip().endswith("ok"), r.stdout)

    def assert_input_error(self, text, *paths, root=None):
        r = self.run_check(*paths, root=root)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)

    def assert_problem(self, line, *paths):
        r = self.run_check(*paths)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(line, r.stdout)
        return r

    def test_clean_tree_passes(self):
        self.assert_clean()

    def test_sentence_length_limit(self):
        self.write("docs/x.md", f"# Title\n\n{words(25)}\n")
        self.assert_clean("docs/x.md")
        self.write("docs/x.md", f"# Title\n\n{words(26)}\n")
        self.assert_problem("docs/x.md:3: V1 sentence has 26 words (max 25)", "docs/x.md")

    def test_code_span_and_hyphenated_word_count_as_one(self):
        self.write("docs/x.md", " ".join(["Word"] * 23) + " `a b c` well-known.\n")
        self.assert_clean("docs/x.md")

    def test_sentence_split(self):
        self.write("docs/x.md", f"{words(20)} {words(20)}\n")
        self.assert_clean("docs/x.md")
        self.write("docs/x.md", " ".join(["Word"] * 20) + " e.g. `x` " + words(10) + "\n")
        self.assert_problem("docs/x.md:1: V1 sentence has 32 words (max 25)", "docs/x.md")

    def test_sentence_reports_its_start_line(self):
        self.write("docs/x.md", f"One here.\nTwo here.\n{words(26)}\n")
        self.assert_problem("docs/x.md:3: V1", "docs/x.md")

    def test_code_front_matter_and_headings_are_skipped(self):
        long = " ".join(["word"] * 30)
        self.write(
            "docs/x.md",
            f"---\ntitle: {long}; x — y\n---\n\n# {long}; a — b\n\n```\n{long}; a — b\n```\n\n~~~\n{long}\n~~~\n",
        )
        self.assert_clean("docs/x.md")

    def test_paragraph_length_limit(self):
        self.write("docs/x.md", "One. " * 6 + "\n")
        self.assert_clean("docs/x.md")
        self.write("docs/x.md", "Intro line.\n\n" + "One. " * 7 + "\n")
        self.assert_problem("docs/x.md:3: V2 paragraph has 7 sentences (max 6)", "docs/x.md")
        self.write("docs/x.md", "- One.\n" * 7)
        self.assert_clean("docs/x.md")

    def test_table_cell_is_a_unit(self):
        self.write("docs/x.md", f"| A | B |\n| -- | -- |\n| {words(26)} | Short. |\n")
        r = self.assert_problem("docs/x.md:3: V1 sentence has 26 words (max 25)", "docs/x.md")
        self.assertNotIn("V3", r.stdout)

    def test_dashes_fail(self):
        for dash in ("—", "–", " -- "):  # noqa: RUF001 - the en dash literal is the voice rule's data
            with self.subTest(dash=dash):
                self.write("docs/x.md", f"One side{dash}other side.\n")
                self.assert_problem("docs/x.md:1: V3 dash", "docs/x.md")
        self.write("docs/x.md", "Run `a -- b` and `c — d`.\n")
        self.assert_clean("docs/x.md")

    def test_semicolon_fails(self):
        self.write("docs/x.md", "One thing; another thing.\n")
        self.assert_problem("docs/x.md:1: V4 semicolon: write two sentences", "docs/x.md")
        self.write("docs/x.md", "Run `a; b` now.\n")
        self.assert_clean("docs/x.md")

    def test_passive_with_agent_fails(self):
        self.write("docs/x.md", "The brief is read by the principal.\n")
        self.assert_problem(
            'docs/x.md:1: V5 passive voice with an agent "is read by": make the agent the subject', "docs/x.md",
        )
        self.write("docs/x.md", "A check is required. The brief, read by the principal, is short.\n")
        self.assert_clean("docs/x.md")

    def test_made_up_term_fails(self):
        self.write("core/roles/x.md", "The circuit breaker stops the work.\n")
        r = self.assert_problem(
            'core/roles/x.md:1: V6 made-up term "circuit breaker": write "growth limit"', "core/roles/x.md",
        )
        self.assertNotIn("glossary", r.stdout)
        self.write("core/roles/x.md", "Name `circuit breaker` once. Add a unit test. Ask review-defender.\n")
        self.assert_clean("core/roles/x.md")
        self.write("core/roles/x.md", "Ship the merge train. Then the train stops.\n")
        r = self.assert_problem('V6 made-up term "merge train"', "core/roles/x.md")
        self.assertIn('V6 made-up term "train"', r.stdout)
        self.assertEqual(r.stdout.count("V6"), 2, r.stdout)

    def test_glossary_term_passes_outside_core_only(self):
        self.write(".agentic/glossary.md", GLOSSARY)
        self.write("docs/x.md", "Each layer adds rules.\n")
        self.assert_clean("docs/x.md")
        self.write("core/x.md", "Each layer adds rules.\n")
        self.assert_problem('core/x.md:1: V6 made-up term "layer"', "core/x.md")
        (self.root / ".agentic/glossary.md").unlink()
        self.assert_problem("or define it in .agentic/glossary.md", "docs/x.md")

    def test_malformed_glossary_is_an_input_error(self):
        self.write("docs/x.md", "Short.\n")
        for bad in ("| layer |  |\n", "| layer | One. |\n| `Layer` | Two. |\n"):
            with self.subTest(bad=bad):
                self.write(".agentic/glossary.md", "| Term | Meaning |\n|---|---|\n" + bad)
                r = self.run_check("docs/x.md")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("ERROR .agentic/glossary.md: row", r.stderr)

    def test_fenced_glossary_example_defines_no_term(self):
        fenced = "```\n| Term | Meaning |\n|---|---|\n| circuit breaker | Example row. |\n```\n"
        self.write(".agentic/glossary.md", GLOSSARY + "\n" + fenced)
        self.write("docs/y.md", "The circuit breaker stops.\n")
        self.assert_problem('docs/y.md:1: V6 made-up term "circuit breaker"', "docs/y.md")

    def test_unnormalized_core_path_keeps_the_core_rule(self):
        self.write(".agentic/glossary.md", GLOSSARY)
        self.write("core/x.md", "Each layer adds rules.\n")
        self.assert_problem('core/x.md:1: V6 made-up term "layer"', "./core/x.md")
        self.assert_problem('core/x.md:1: V6 made-up term "layer"', str(self.root / "core//x.md"))

    def test_directory_is_an_input_error(self):
        self.assert_input_error("ERROR core: not a regular file", "core")

    def test_path_outside_root_is_an_input_error(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "x.md"
        target.write_text("Short.\n", encoding="utf-8")
        self.assert_input_error("outside the repository", str(target))
        self.assert_input_error("outside the repository", "../" + Path(outside.name).name + "/x.md")
        (self.root / "docs").mkdir()
        (self.root / "docs/link.md").symlink_to(target)
        self.assert_input_error("ERROR docs/link.md: outside the repository", "docs/link.md")

    def test_root_outside_the_repository_is_an_input_error(self):
        self.assert_input_error("ERROR --root", "core/FLOW.md", root=self.root.parent)

    def test_root_defaults_to_the_current_folder(self):
        self.write("docs/x.md", "One; two.\n")
        r = subprocess.run([sys.executable, str(self.script)], capture_output=True, text=True, timeout=30, cwd=self.root,
                           check=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("docs/x.md:1: V4", r.stdout)

    def test_root_outside_the_current_folder_is_an_input_error(self):
        sibling = tempfile.TemporaryDirectory()
        self.addCleanup(sibling.cleanup)
        self.assert_input_error("ERROR --root", root=Path(sibling.name))

    def test_full_scope_without_agentic_folder_is_an_input_error(self):
        (self.root / ".agentic").rmdir()
        self.assert_input_error("no .agentic folder")

    def test_upstream_symlink_holding_this_repository_is_an_input_error(self):
        (self.root / ".agentic/upstream").symlink_to("..")
        self.assert_input_error("ERROR .agentic/upstream: points at")
        (self.root / ".agentic/upstream").unlink()
        (self.root / ".agentic/upstream").symlink_to(".")
        self.assert_input_error("ERROR .agentic/upstream: points at")

    def test_upstream_symlink_inside_this_repository_is_an_input_error(self):
        (self.root / ".agentic/roles").mkdir()
        (self.root / ".agentic/upstream").symlink_to("roles")
        self.assert_input_error("inside this repository")

    def test_upstream_symlink_to_another_folder_is_skipped(self):
        shared = tempfile.TemporaryDirectory()
        self.addCleanup(shared.cleanup)
        (Path(shared.name) / "x.md").write_text("One; two.\n", encoding="utf-8")
        (self.root / ".agentic/upstream").symlink_to(shared.name)
        self.assert_clean()

    def test_file_over_the_size_cap_is_an_input_error(self):
        self.write("docs/big.md", "Short.\n" * (1024 * 1024 // 7 + 1))
        self.assert_input_error("ERROR docs/big.md: larger than", "docs/big.md")

    def test_missing_named_path_is_an_input_error(self):
        r = self.run_check("docs/missing.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR docs/missing.md", r.stderr)
        self.assertIn("voice check: 1 files, ok, 1 input errors", r.stdout)

    def test_non_utf8_file_is_an_input_error(self):
        path = self.root / "docs/x.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"caf\xe9\n")
        r = self.run_check("docs/x.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR docs/x.md", r.stderr)

    def test_named_paths_limit_the_check(self):
        self.write("docs/bad.md", "One; two.\n")
        self.write("docs/good.md", "Short.\n")
        self.assert_clean("docs/good.md")
        self.assert_problem("docs/bad.md:1: V4", "docs/bad.md")

    def test_full_scope_skips_frozen_and_local_files(self):
        self.write("docs/adr/x.md", "One; two.\n")
        self.write(".agentic/x.local.md", "One; two.\n")
        self.write(".agentic/upstream/core/x.md", "One; two.\n")
        self.write(".claude/agents/README.md", "One; two.\n")
        self.write("agent-artifacts/README.md", "One; two.\n")
        self.assert_clean()
        self.write("tools/README.md", "One; two.\n")
        self.write("AGENTS.md", "Three — four.\n")
        r = self.assert_problem("tools/README.md:1: V4" )
        self.assertIn("AGENTS.md:1: V3", r.stdout)
        self.assertIn("voice check: 3 files, 2 problems", r.stdout)


if __name__ == "__main__":
    unittest.main()
