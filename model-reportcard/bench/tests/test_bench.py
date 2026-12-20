"""Unit tests for check parsing and seed discovery without Nix."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import bench


def make_task(root: Path, name: str, **overrides: object) -> Path:
    """Write one minimal synthetic task folder under a test root."""
    task_dir = root / name
    (task_dir / "workspace").mkdir(parents=True)
    (task_dir / "hidden").mkdir()
    (task_dir / "prompt.md").write_text(
        "## Candidate\n\nFix the seed.\n",
        encoding="utf-8",
    )
    (task_dir / "hidden" / "HiddenTest.py").write_text(
        "print('CHECK a PASS')\n",
        encoding="utf-8",
    )
    config: dict[str, object] = {
        "shell": "bench-python",
        "tools": "read,write,edit,bash",
        "max_turns": 12,
        "build_cmd": "python3 -m compileall -q src",
        "hidden_cmd": "python3 test/HiddenTest.py",
        "hidden_files": {"HiddenTest.py": "test/HiddenTest.py"},
    }
    config.update(overrides)
    (task_dir / "task.json").write_text(json.dumps(config), encoding="utf-8")
    return task_dir


class ParseChecksTests(unittest.TestCase):
    """Cover the structured CHECK line reader."""

    def test_parses_pass_and_fail_with_detail(self) -> None:
        text = (
            "compiler noise\n"
            "CHECK nested_commit_atomicity PASS\n"
            "CHECK inner_err FAIL expected 2 writes, got 1\n"
            "CHECK trailing FAIL\n"
        )
        self.assertEqual(
            bench.parse_checks(text),
            {
                "nested_commit_atomicity": True,
                "inner_err": False,
                "trailing": False,
            },
        )

    def test_ignores_unstructured_and_prefix_lines(self) -> None:
        text = "XCHECK a PASS\nCHECK broken maybe\nCHECK b PASS extra detail\n"
        self.assertEqual(bench.parse_checks(text), {"b": True})

    def test_summarizes_score_with_no_checks(self) -> None:
        self.assertEqual(bench.summarize_checks({}), (0, 0, None))
        self.assertEqual(
            bench.summarize_checks({"a": True, "b": False}),
            (1, 2, 0.5),
        )


class DiscoveryTests(unittest.TestCase):
    """Cover task folder discovery without launching Nix or Pi."""

    def test_discovers_tasks_in_name_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-test-") as temp:
            root = Path(temp)
            make_task(root, "zeta")
            make_task(root, "alpha", read_only=True)
            (root / "not-a-task").mkdir()
            tasks = bench.discover_tasks(root)
        self.assertEqual([task.name for task in tasks], ["alpha", "zeta"])
        self.assertEqual(tasks[0].shell, "bench-python")
        self.assertEqual(tasks[0].tools, "read,write,edit,bash")
        self.assertEqual(tasks[0].max_turns, 12)
        self.assertTrue(tasks[0].read_only)
        self.assertEqual(
            tasks[1].hidden_files,
            (("HiddenTest.py", "test/HiddenTest.py"),),
        )

    def test_rejects_hidden_source_outside_hidden_folder(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-test-") as temp:
            root = Path(temp)
            make_task(
                root,
                "escape",
                hidden_files={"../outside.py": "test/HiddenTest.py"},
            )
            with self.assertRaises(ValueError):
                bench.discover_tasks(root)

    def test_missing_root_discovers_nothing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-test-") as temp:
            self.assertEqual(bench.discover_tasks(Path(temp) / "absent"), ())


class SeedVerdictTests(unittest.TestCase):
    """Cover the different seed rules for coding and read-only tasks."""

    def test_coding_seed_needs_three_hidden_failures(self) -> None:
        """A coding seed is valid only when enough checks fail on the seed."""
        self.assertTrue(bench.seed_verdict(False, True, 0, 3))
        self.assertFalse(bench.seed_verdict(False, True, 0, 2))
        self.assertFalse(bench.seed_verdict(False, False, 0, 6))

    def test_readonly_seed_needs_all_checks_green(self) -> None:
        """A read-only seed must not fail any workspace integrity check."""
        self.assertTrue(bench.seed_verdict(True, True, 0, 0))
        self.assertFalse(bench.seed_verdict(True, True, 0, 1))
        self.assertFalse(bench.seed_verdict(True, True, 1, 0))


class GitDetectionTests(unittest.TestCase):
    """Cover workspace change detection without launching Nix or Pi."""

    def test_lists_modified_and_untracked_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-git-") as temp:
            root = Path(temp)
            setup = (
                ("init", "-q"),
                ("config", "user.email", "bench@example.invalid"),
                ("config", "user.name", "bench"),
            )
            for arguments in setup:
                subprocess.run(
                    ["git", "-C", str(root), *arguments],
                    check=True,
                    capture_output=True,
                )
            (root / "tracked.txt").write_text("one\n", encoding="utf-8")
            subprocess.run(
                ["git", "-C", str(root), "add", "-A"],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-qm", "initial"],
                check=True,
                capture_output=True,
            )
            self.assertEqual(bench.modified_paths(root), ())
            (root / "tracked.txt").write_text("two\n", encoding="utf-8")
            (root / "new.txt").write_text("new\n", encoding="utf-8")
            actual = bench.modified_paths(root)
        self.assertEqual(actual, ("new.txt", "tracked.txt"))


if __name__ == "__main__":
    unittest.main()
