"""Unit tests for check parsing and seed discovery without Nix."""

import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import external_bench

import bench


def make_task(root: Path, name: str, **overrides: object) -> Path:
    """Write one minimal synthetic task folder under a test root."""
    task_dir = root / name
    (task_dir / "workspace").mkdir(parents=True)
    (task_dir / "hidden").mkdir()
    (task_dir / "workspace" / "seed.txt").write_text("seed\n", encoding="utf-8")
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

    def test_run_eval_returns_timeout_code_instead_of_raising(self) -> None:
        """An evaluation timeout becomes exit 124 after the subprocess limit."""
        timeout_result = subprocess.CompletedProcess(["nix"], 124, "", "timeout")
        with patch.object(bench, "run_with_timeout", return_value=timeout_result):
            code, output = bench.run_eval("bench-python", Path(tempfile.gettempdir()), "true")
        self.assertEqual((code, output), (124, ""))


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


class SeedFailureThresholdTests(unittest.TestCase):
    """Cover task-specific hidden-failure thresholds."""

    def test_task_can_lower_min_seed_failures(self) -> None:
        """A task with one aggregate gate can declare a threshold of one."""
        with tempfile.TemporaryDirectory(prefix="bench-threshold-") as temp:
            root = Path(temp)
            make_task(root, "jmh", min_seed_failures=1)
            task = bench.discover_tasks(root)[0]
        self.assertEqual(task.min_seed_failures, 1)
        self.assertFalse(bench.seed_verdict(False, True, 0, 1))
        self.assertTrue(bench.seed_verdict(False, True, 0, 1, task.min_seed_failures))

    def test_min_seed_failures_must_be_positive(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-threshold-") as temp:
            root = Path(temp)
            make_task(root, "bad", min_seed_failures=0)
            with self.assertRaises(ValueError):
                bench.discover_tasks(root)


class SelectionAndBatchTests(unittest.TestCase):
    """Cover named task selection and the parallel batch summary."""

    def test_tasks_selects_named_tasks_in_requested_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-selection-") as temp:
            root = Path(temp)
            make_task(root, "beta")
            make_task(root, "alpha")
            make_task(root, "gamma")
            seen: list[str] = []

            def fake_evaluate(
                task: bench.TaskSpec,
                _out: Path,
                _settings: bench.RunSettings,
                max_iters: int = 1,
            ) -> dict[str, object]:
                seen.append(task.name)
                return {"task": task.name, "iters": max_iters}

            with (
                patch.object(bench, "TASKS_ROOT", root),
                patch.object(bench, "evaluate_task", fake_evaluate),
            ):
                code = bench.main(
                    [
                        "--tasks",
                        "beta, alpha",
                        "--out",
                        str(root / "out"),
                        "--base-url",
                        "http://example.invalid",
                        "--model",
                        "test-model",
                    ],
                )
        self.assertEqual(code, 0)
        self.assertEqual(seen, ["beta", "alpha"])

    def test_parallel_batch_summary_records_concurrency(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-parallel-") as temp:
            root = Path(temp)
            make_task(root, "beta")
            make_task(root, "alpha")
            barrier = threading.Barrier(2, timeout=5)
            seen: list[str] = []
            lock = threading.Lock()

            def fake_evaluate(
                task: bench.TaskSpec,
                _out: Path,
                _settings: bench.RunSettings,
                _max_iters: int = 1,
            ) -> dict[str, object]:
                barrier.wait()
                with lock:
                    seen.append(task.name)
                return {
                    "task": task.name,
                    "compiles": True,
                    "hidden_passed": 2,
                    "hidden_total": 2,
                    "auto_score": 1.0,
                    "iters": 1,
                    "launch_exit_code": 0,
                }

            out = root / "out"
            with (
                patch.object(bench, "TASKS_ROOT", root),
                patch.object(bench, "evaluate_task", fake_evaluate),
            ):
                code = bench.main(
                    [
                        "--all",
                        "--parallel",
                        "2",
                        "--out",
                        str(out),
                        "--base-url",
                        "http://example.invalid",
                        "--model",
                        "test-model",
                    ],
                )
            batch_path = out / "batch.json"
            batch = json.loads(batch_path.read_text(encoding="utf-8"))
            mode = batch_path.stat().st_mode & 0o777
        self.assertEqual(code, 0)
        self.assertEqual(sorted(seen), ["alpha", "beta"])
        self.assertEqual(mode, 0o600)
        self.assertEqual(batch["concurrency"], 2)
        self.assertIn("started_utc", batch)
        self.assertIn("finished_utc", batch)
        self.assertGreaterEqual(batch["batch_minutes"], 0.0)
        self.assertEqual(
            [summary["task"] for summary in batch["tasks"]],
            ["alpha", "beta"],
        )
        self.assertTrue(all(summary["iters"] == 1 for summary in batch["tasks"]))

    def test_parallel_and_max_iters_reject_zero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-zero-") as temp:
            out = Path(temp) / "out"
            for flag in ("--parallel", "--max-iters"):
                with self.subTest(flag=flag), self.assertRaises(SystemExit):
                    bench.main(
                        [
                            "--all",
                            flag,
                            "0",
                            "--out",
                            str(out),
                            "--base-url",
                            "http://example.invalid",
                            "--model",
                            "test-model",
                        ],
                    )


class RepairLoopTests(unittest.TestCase):
    """Cover repair feedback without launching Pi or leaking hidden files."""

    def test_repair_prompt_has_no_hidden_source(self) -> None:
        hidden_marker = "SECRET_HIDDEN_SOURCE_MARKER"
        with tempfile.TemporaryDirectory(prefix="bench-repair-") as temp:
            root = Path(temp)
            task_dir = make_task(root, "repair")
            (task_dir / "hidden" / "HiddenTest.py").write_text(
                f"print({hidden_marker!r})\n"
                "print('CHECK speedup FAIL')\n"
                "print('CHECK sanity PASS')\n",
                encoding="utf-8",
            )
            task = bench.load_task(task_dir)
            settings = bench.RunSettings(
                base_url="http://example.invalid",
                model="test-model",
                max_turns=None,
                max_tokens=100,
            )
            prompts: list[str] = []
            launch_count = [0]
            hidden_count = [0]

            def fake_launch(
                task_spec: bench.TaskSpec,
                workspace: Path,
                run_out: Path,
                _run_settings: bench.RunSettings,
                prompt_path: Path | None = None,
            ) -> int:
                launch_count[0] += 1
                self.assertFalse((workspace / "test" / "HiddenTest.py").exists())
                if prompt_path is not None:
                    prompts.append(prompt_path.read_text(encoding="utf-8"))
                metadata = {
                    "task": task_spec.name,
                    "started_utc": f"start-{launch_count[0]}",
                    "finished_utc": f"end-{launch_count[0]}",
                    "elapsed_ms": launch_count[0] * 100,
                    "turns": launch_count[0],
                    "tool_calls": launch_count[0] + 1,
                    "tool_errors": 1 if launch_count[0] == 1 else 0,
                    "output_tokens": launch_count[0] * 10,
                    "reasoning_tokens": launch_count[0] * 2,
                    "cost_usd": launch_count[0] / 10,
                }
                bench.write_private(
                    run_out / "metadata.json",
                    f"{json.dumps(metadata)}\n",
                )
                bench.write_private(run_out / "evidence.jsonl", "{}\n")
                return 0

            def fake_eval(
                _shell: str,
                workspace: Path,
                command: str,
            ) -> tuple[int, str]:
                candidate = workspace.parent / "workspace"
                self.assertFalse((candidate / "test" / "HiddenTest.py").exists())
                self.assertTrue((workspace / "test" / "HiddenTest.py").exists())
                if command == task.build_cmd:
                    return 0, ""
                hidden_count[0] += 1
                if hidden_count[0] == 1:
                    return 0, "CHECK speedup FAIL\nCHECK sanity PASS\n"
                return 0, "CHECK speedup PASS\nCHECK sanity PASS\n"

            out = root / "out"
            with (
                patch.object(bench, "run_launch", fake_launch),
                patch.object(bench, "run_eval", fake_eval),
            ):
                record = bench.evaluate_task(task, out, settings, max_iters=3)
            run_out = out / task.name
            eval_record = json.loads(
                (run_out / "eval.json").read_text(encoding="utf-8"),
            )
            metadata = json.loads(
                (run_out / "metadata.json").read_text(encoding="utf-8"),
            )
            evidence = (run_out / "evidence.jsonl").read_text(encoding="utf-8")
            per_iteration = tuple(
                (run_out / f"iter-{number}" / name).is_file()
                for number in (1, 2)
                for name in ("metadata.json", "evidence.jsonl")
            )
        self.assertEqual(launch_count[0], 2)
        self.assertEqual(len(prompts), 1)
        self.assertIn("compiles: PASS", prompts[0])
        self.assertIn("- speedup", prompts[0])
        self.assertNotIn("sanity", prompts[0])
        self.assertNotIn("CHECK", prompts[0])
        self.assertNotIn(hidden_marker, prompts[0])
        self.assertEqual(record["iters"], 2)
        self.assertEqual(
            record["iteration_history"],
            [
                {
                    "iter": 1,
                    "compiles": True,
                    "hidden_passed": 1,
                    "hidden_total": 2,
                    "auto_score": 0.5,
                },
                {
                    "iter": 2,
                    "compiles": True,
                    "hidden_passed": 2,
                    "hidden_total": 2,
                    "auto_score": 1.0,
                },
            ],
        )
        self.assertEqual(eval_record["iters"], 2)
        self.assertEqual(eval_record["iteration_history"], record["iteration_history"])
        self.assertEqual(metadata["iters"], 2)
        self.assertEqual(metadata["started_utc"], "start-1")
        self.assertEqual(metadata["finished_utc"], "end-2")
        self.assertEqual(metadata["elapsed_ms"], 300)
        self.assertEqual(metadata["turns"], 3)
        self.assertEqual(metadata["tool_calls"], 5)
        self.assertEqual(metadata["tool_errors"], 1)
        self.assertEqual(metadata["output_tokens"], 30)
        self.assertEqual(metadata["reasoning_tokens"], 6)
        self.assertAlmostEqual(metadata["cost_usd"], 0.3)
        self.assertTrue(all(per_iteration))
        self.assertEqual(evidence, "{}\n{}\n")


    def test_hidden_timeout_is_not_solved(self) -> None:
        """A build pass plus a hidden timeout must not stop the repair loop."""
        with tempfile.TemporaryDirectory(prefix="bench-timeout-") as temp:
            root = Path(temp)
            task_dir = make_task(root, "timeout-task")
            task = bench.load_task(task_dir)
            settings = bench.RunSettings(
                base_url="http://example.invalid",
                model="test-model",
                max_turns=None,
                max_tokens=100,
            )
            launch_count = [0]
            def fake_launch(
                _task_spec: object,
                _workspace: Path,
                run_out: Path,
                _settings: object,
                _prompt_path: object = None,
            ) -> int:
                launch_count[0] += 1
                metadata = {
                    "started_utc": "start",
                    "finished_utc": "end",
                    "elapsed_ms": 10,
                }
                bench.write_private(run_out / "metadata.json", json.dumps(metadata) + "\n")
                bench.write_private(run_out / "evidence.jsonl", "{}\n")
                return 0
            def fake_eval(_shell: str, _workspace: Path, command: str) -> tuple[int, str]:
                if command == task.build_cmd:
                    return 0, ""
                return 124, ""
            with (
                patch.object(bench, "run_launch", fake_launch),
                patch.object(bench, "run_eval", fake_eval),
            ):
                record = bench.evaluate_task(task, root / "out", settings, max_iters=2)
        self.assertEqual(launch_count[0], 2)
        self.assertEqual(record["iters"], 2)


class ExternalBenchSourcesTest(unittest.TestCase):
    def test_discover_and_list_synthetic_sources(self) -> None:
        """The helper reads BENCH_* paths and lists available exercise folders."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            polyglot = root / "polyglot"
            for language in ("python", "rust"):
                exercise = (
                    polyglot / language / "exercises" / "practice" / f"ex-{language}"
                )
                exercise.mkdir(parents=True)
                (exercise / "README.md").write_text(language, encoding="utf-8")
            environ = {
                "BENCH_POLYGLOT_SRC": str(polyglot),
                "BENCH_LOCAL_LLM_SRC": str(root / "absent"),
            }
            sources = external_bench.discover_sources(environ)
            self.assertEqual(len(sources), 4)
            self.assertEqual(sources[2].name, "polyglot")
            self.assertTrue(sources[2].available)
            self.assertFalse(sources[3].available)
            text = external_bench.list_text(sources)
            self.assertIn("polyglot/python: 1 exercises", text)
            self.assertIn("polyglot/rust: 1 exercises", text)
            self.assertIn("BENCH_AA_AGENTPERF_SRC=<unset> [unavailable]", text)


class ExternalBenchSampleTest(unittest.TestCase):
    def test_sample_polyglot_is_deterministic_and_bounded(self) -> None:
        """Sampling takes the first sorted exercises and rejects bad requests."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            polyglot = root / "polyglot"
            practice = polyglot / "python" / "exercises" / "practice"
            for name in ("zeta", "alpha", "mid"):
                exercise = practice / name
                exercise.mkdir(parents=True)
                (exercise / "README.md").write_text(name, encoding="utf-8")
            out = root / "out"
            copied = external_bench.sample_polyglot(polyglot, "python", 2, out)
            self.assertEqual([path.name for path in copied], ["alpha", "mid"])
            self.assertEqual(
                (out / "python" / "alpha" / "README.md").read_text(encoding="utf-8"),
                "alpha",
            )
            self.assertFalse((out / "python" / "zeta").exists())
            with self.assertRaises(ValueError):
                external_bench.sample_polyglot(polyglot, "python", 9, out)
            with self.assertRaises(ValueError):
                external_bench.sample_polyglot(polyglot, "ruby", 1, out)



class BenchmarkIntegrityTests(unittest.TestCase):
    """Integrity policy rejects prohibited build-file edits before scoring."""

    def _run_with_edit(self, edited_path: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="bench-integrity-") as temp:
            root = Path(temp)
            task_dir = make_task(
                root,
                "with-integrity",
                build_cmd="true",
                hidden_cmd="true",
                integrity={
                    "allowed_prefixes": ["lib/"],
                    "allowed_suffixes": [".ml"],
                    "protected_paths": ["dune-project", "*/dune"],
                    "expected_checks": ["a", "b"],
                },
            )
            (task_dir / "workspace" / "lib").mkdir()
            (task_dir / "workspace" / "lib" / "seed.ml").write_text("let x = 1\n")
            (task_dir / "workspace" / "dune-project").write_text("(lang dune 3.0)\n")
            task = bench.load_task(task_dir)
            settings = bench.RunSettings(
                base_url="http://example.invalid",
                model="test-model",
                max_turns=None,
                max_tokens=100,
            )
            out = root / "out"

            def fake_launch(
                _task_spec: object,
                workspace: Path,
                run_out: Path,
                _settings: object,
                _prompt_path: object = None,
            ) -> int:
                target = workspace / edited_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("changed\n")
                run_out.mkdir(parents=True, exist_ok=True)
                (run_out / "metadata.json").write_text(
                    json.dumps(
                        {
                            "status": "completed",
                            "stop_reason": "stop",
                            "turns": 1,
                            "elapsed_ms": 10,
                        },
                    ),
                )
                return 0

            def fake_eval(_shell: str, _workspace: Path, command: str) -> tuple[int, str]:
                if command == task.hidden_cmd:
                    return 0, "CHECK a PASS\nCHECK b PASS\n"
                return 0, ""

            with (
                patch.object(bench, "run_launch", side_effect=fake_launch),
                patch.object(bench, "run_eval", side_effect=fake_eval),
            ):
                return bench.evaluate_task(task, out, settings, max_iters=1)

    def test_prohibited_build_file_edit_cannot_pass(self) -> None:
        record = self._run_with_edit("dune-project")
        self.assertFalse(record["score_profile"]["pass_at_n"])
        self.assertFalse(record["integrity_ok"])
        self.assertEqual(record["outcome"], "integrity_violation")
        self.assertEqual(record["delivered_acceptance"], 0.0)

    def test_allowed_source_edit_can_pass(self) -> None:
        record = self._run_with_edit("lib/fix.ml")
        self.assertTrue(record["score_profile"]["pass_at_n"])
        self.assertTrue(record["integrity_ok"])
        self.assertEqual(record["outcome"], "solved")
        self.assertEqual(record["delivered_acceptance"], 100.0)

    def test_lean_spec_tokens_and_fail_closed_iter_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-lean-") as temp:
            root = Path(temp)
            overrides: dict[str, object] = {"shell": "bench-lean"}
            task, settings = bench.load_task(make_task(root, "lean-t", **overrides)), bench.RunSettings("http://x", "m", None, 100)
            with patch.object(bench.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as m_run, patch.object(bench, "run_with_timeout", return_value=subprocess.CompletedProcess([], 0, "", "")) as m_ev:
                bench.run_launch(task, root, root / "o", settings)
                bench.run_eval("bench-lean", root, "true")
            agg = bench.aggregate_metadata(({"input_tokens": 3, "cache_read_tokens": 2, "cache_write_tokens": 1, "total_tokens": 6}, {"input_tokens": 4, "total_tokens": 4}), 2)
            self.assertEqual(("--lean-spec" in m_run.call_args.args[0], m_ev.call_args.kwargs["env"]["LEAN_STACK_SIZE_KB"], agg["input_tokens"], agg["cache_read_tokens"], agg["cache_write_tokens"], agg["total_tokens"]), (True, "131072", 7, 2, 1, 10))
            (root / "out" / "lean-t" / "iter-1").mkdir(parents=True)
            self.assertRaises(FileExistsError, bench.evaluate_task, task, root / "out", settings, 1)


class SymlinkHardeningTests(unittest.TestCase):
    """Cover dangling symlinks during eval copy and hidden-file symlink hardening."""

    def test_evaluate_task_handles_dangling_symlinks_and_skips_dune_sandbox(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-symlink-") as temp:
            root = Path(temp)
            task_dir = make_task(
                root,
                "dune-symlinks",
                build_cmd="true",
                hidden_cmd="true",
            )
            task = bench.load_task(task_dir)
            settings = bench.RunSettings(
                base_url="http://example.invalid",
                model="test-model",
                max_turns=None,
                max_tokens=100,
            )
            seen_eval_workspaces: list[Path] = []

            def fake_launch(
                _task_spec: bench.TaskSpec,
                workspace: Path,
                run_out: Path,
                _run_settings: bench.RunSettings,
                _prompt_path: Path | None = None,
            ) -> int:
                (workspace / "seed.txt").write_text("fixed\n", encoding="utf-8")
                sandbox_dir = (
                    workspace / "_build" / ".sandbox" / "abc123" / "default" / "test"
                )
                sandbox_dir.mkdir(parents=True)
                (sandbox_dir / "trace_test.exe").symlink_to(
                    root / "missing-sandbox-target.exe",
                )
                build_default = workspace / "_build" / "default"
                build_default.mkdir(parents=True)
                (build_default / "dangling.exe").symlink_to(
                    root / "missing-build-target.exe",
                )
                bench.write_private(
                    run_out / "metadata.json",
                    json.dumps(
                        {
                            "status": "completed",
                            "stop_reason": "stop",
                            "turns": 1,
                            "elapsed_ms": 10,
                        },
                    )
                    + "\n",
                )
                bench.write_private(run_out / "evidence.jsonl", "{}\n")
                return 0

            def fake_eval(
                _shell: str,
                eval_workspace: Path,
                command: str,
            ) -> tuple[int, str]:
                seen_eval_workspaces.append(eval_workspace)
                self.assertFalse((eval_workspace / "_build" / ".sandbox").exists())
                self.assertTrue(
                    (eval_workspace / "_build" / "default" / "dangling.exe").is_symlink(),
                )
                self.assertTrue((eval_workspace / "test" / "HiddenTest.py").is_file())
                if command == task.hidden_cmd:
                    return 0, "CHECK a PASS\n"
                return 0, ""

            with (
                patch.object(bench, "run_launch", side_effect=fake_launch),
                patch.object(bench, "run_eval", side_effect=fake_eval),
            ):
                record = bench.evaluate_task(task, root / "out", settings, max_iters=1)
        self.assertEqual(record["outcome"], "solved")
        self.assertTrue(seen_eval_workspaces)

    def test_copy_hidden_files_unlinks_dest_symlink_and_rejects_escaping_parent(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="bench-hidden-symlink-") as temp:
            root = Path(temp)
            task_dir = make_task(root, "symlink-target")
            task = bench.load_task(task_dir)

            outside_file = root / "outside.py"
            outside_file.write_text("sentinel\n", encoding="utf-8")
            workspace = root / "ws-dest-symlink"
            (workspace / "test").mkdir(parents=True)
            dest = workspace / "test" / "HiddenTest.py"
            dest.symlink_to(outside_file)

            bench.copy_hidden_files(task, workspace)
            self.assertFalse(dest.is_symlink())
            self.assertTrue(dest.is_file())
            self.assertEqual(
                dest.read_text(encoding="utf-8"),
                "print('CHECK a PASS')\n",
            )
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "sentinel\n")

            outside_dir = root / "outside-dir"
            outside_dir.mkdir()
            ws_escape = root / "ws-parent-escape"
            ws_escape.mkdir()
            (ws_escape / "test").symlink_to(outside_dir)
            with self.assertRaises(ValueError):
                bench.copy_hidden_files(task, ws_escape)
            self.assertFalse((outside_dir / "HiddenTest.py").exists())

            nested_dir = make_task(
                root,
                "symlink-nested",
                hidden_files={"HiddenTest.py": "a/b/HiddenTest.py"},
            )
            nested_task = bench.load_task(nested_dir)
            ws_nested = root / "ws-nested-escape"
            ws_nested.mkdir()
            (ws_nested / "a").symlink_to(outside_dir)
            with self.assertRaises(ValueError):
                bench.copy_hidden_files(nested_task, ws_nested)
            self.assertFalse((outside_dir / "b").exists())

            ws_loop = root / "ws-parent-loop"
            ws_loop.mkdir()
            (ws_loop / "test").symlink_to("test")
            with self.assertRaises(ValueError):
                bench.copy_hidden_files(task, ws_loop)


if __name__ == "__main__":
    unittest.main()
