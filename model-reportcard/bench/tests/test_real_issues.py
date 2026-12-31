"""Tests for the deterministic historical-issue runner."""

import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import patch

from suites import real_issues


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, errors="replace",
    ).strip()


class OracleTests(unittest.TestCase):
    """A seed must fail and a truth state must pass without model review."""

    def test_seed_fails_and_truth_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-test-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            (overlay / "app.py").parent.mkdir(parents=True)
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            task = {
                "name": "synthetic",
                "source_repo": str(repo),
                "base_ref": base,
                "_truth_overlay": str(overlay),
                "hidden_paths": ["test_app.py"],
                "eval_cmd": "python3 test_app.py",
            }
            scratch = root / "scratch"
            with patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(scratch)}):
                base_ws = root / "base-ws"
                base_sha = real_issues.prepare_workspace(task, base_ws, truth=False)
                seed = real_issues.evaluate(task, base_ws, base_sha)
                truth_ws = root / "truth-ws"
                truth_sha = real_issues.prepare_workspace(task, truth_ws, truth=True)
                truth = real_issues.evaluate(task, truth_ws, truth_sha)
        self.assertFalse(seed["pass"])
        self.assertFalse(seed["checks"]["hidden_suite_passes"])
        self.assertTrue(truth["pass"])
        self.assertTrue(truth["checks"]["hidden_suite_passes"])
        self.assertTrue(truth["checks"]["no_hidden_test_edits"])

    def test_eval_json_aggregates_iteration_telemetry(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-agg-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            task = {
                "name": "aggregate-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "eval_cmd": "false",
                "prompt": "Make it pass.",
            }
            original_run = real_issues.subprocess.run

            def fake_run(argv: Sequence[object], *args: object, **kwargs: object) -> subprocess.CompletedProcess[object]:
                if any(str(part) == str(real_issues.LAUNCH_SCRIPT) for part in argv):
                    out_dir = Path(argv[argv.index("--out") + 1])
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "metadata.json").write_text(
                        json.dumps(
                            {
                                "status": "completed",
                                "turns": 3,
                                "tool_calls": 5,
                                "elapsed_ms": 1000,
                                "input_tokens": 100,
                                "output_tokens": 20,
                                "total_tokens": 120,
                                "cost_usd": 0.25,
                            },
                        ),
                        encoding="utf-8",
                    )
                    return subprocess.CompletedProcess(argv, 0)
                return original_run(argv, *args, **kwargs)

            out = root / "out"
            with (
                patch.dict(
                    os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
                ),
                patch.object(real_issues.subprocess, "run", fake_run),
            ):
                rec = real_issues.run_one(task, "raw", out, "http://x", "m", 2, 0, 10)
            saved = json.loads((out / task["name"] / "eval.json").read_text())
        for result in (rec, saved):
            self.assertEqual(result["turns"], 6)
            self.assertEqual(result["tool_calls"], 10)
            self.assertEqual(result["elapsed_ms"], 2000)
            self.assertEqual(result["input_tokens"], 200)
            self.assertEqual(result["output_tokens"], 40)
            self.assertEqual(result["total_tokens"], 240)
            self.assertAlmostEqual(result["cost_usd"], 0.5)

    def test_cached_eval_requires_matching_prompt_fixture_and_schema(self) -> None:
        task = {
            "name": "csharp-utils-sql-cache",
            "fixture_version": "v4",
            "_prompt_sha256": "newhash",
        }
        base = {
            "task": task["name"],
            "model": "m",
            "mode": "raw",
            "fixture_version": "v4",
            "prompt_sha256": "newhash",
            "execution_mode": "unrecorded",
            "score_profile": {"schema_version": 2},
        }
        cached_eval_compatible = vars(real_issues)["_cached_eval_compatible"]
        self.assertTrue(cached_eval_compatible(base, task, "raw", "m"))
        old_prompt = dict(base, prompt_sha256="oldhash")
        self.assertFalse(cached_eval_compatible(old_prompt, task, "raw", "m"))
        old_schema = dict(base, score_profile={"schema_version": 1})
        self.assertFalse(cached_eval_compatible(old_schema, task, "raw", "m"))
        other_model = dict(base, model="other")
        self.assertFalse(cached_eval_compatible(other_model, task, "raw", "m"))

    def test_timeout_is_non_convergence_even_if_workspace_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-timeout-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            task = {
                "name": "timeout-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "eval_cmd": "grep -q 'VALUE = 2' app.py",
                "prompt": "Set VALUE to 2.",
            }
            original_run = real_issues.subprocess.run

            def fake_run(argv: Sequence[object], *args: object, **kwargs: object) -> subprocess.CompletedProcess[object]:
                if any(str(part) == str(real_issues.LAUNCH_SCRIPT) for part in argv):
                    workspace = Path(argv[argv.index("--workspace") + 1])
                    (workspace / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                    out_dir = Path(argv[argv.index("--out") + 1])
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "metadata.json").write_text(
                        json.dumps({"status": "launch-timeout", "elapsed_ms": 1200000}),
                        encoding="utf-8",
                    )
                    return subprocess.CompletedProcess(argv, 124)
                return original_run(argv, *args, **kwargs)

            with (
                patch.dict(
                    os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
                ),
                patch.object(real_issues.subprocess, "run", fake_run),
            ):
                rec = real_issues.run_one(
                    task, "raw", root / "out", "http://x", "m", 1, 0, 1200,
                )
        self.assertFalse(rec["pass"])
        self.assertFalse(rec["launch_completed"])
        self.assertEqual(rec["outcome"], "non_convergence")

    def test_existing_skip_marker_in_unchanged_file_is_not_flagged(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-skip-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "old_test.py").write_text("@Ignore\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            task = {
                "name": "skip-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "_truth_overlay": str(overlay),
                "hidden_paths": ["test_app.py"],
                "eval_cmd": "python3 test_app.py",
            }
            with patch.dict(
                os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
            ):
                ws = root / "ws"
                sha = real_issues.prepare_workspace(task, ws, truth=False)
                (ws / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                rec = real_issues.evaluate(task, ws, sha)
        self.assertTrue(rec["checks"]["no_test_skip_added"])
        self.assertTrue(rec["checks"]["hidden_suite_passes"])


class HardeningTests(unittest.TestCase):
    """Integrity isolation, result parsing, and component profiles."""

    def _repo(self, root: Path) -> tuple[Path, str]:
        repo = root / "repo"
        (repo / "src").mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        git(repo, "config", "user.email", "bench@example.invalid")
        git(repo, "config", "user.name", "bench")
        (repo / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        (repo / "protected.txt").write_text("keep\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "base")
        return repo, git(repo, "rev-parse", "HEAD")

    def test_clean_baseline_rejects_protected_and_unexpected_edits(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-hard-") as temp:
            root = Path(temp)
            repo, base = self._repo(root)
            task = {
                "name": "hardening-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "allowed_production_paths": ["src/*"],
                "protected_paths": ["protected.txt"],
                "eval_cmd": "grep -q 'VALUE = 2' src/app.py",
            }
            with patch.dict(
                os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
            ):
                ws = root / "ws"
                sha = real_issues.prepare_workspace(task, ws, truth=False)
                (ws / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                good = real_issues.evaluate(task, ws, sha)
                self.assertTrue(good["integrity_ok"])
                self.assertTrue(good["pass"], good["checks"])
                (ws / "protected.txt").write_text("changed\n", encoding="utf-8")
                (ws / "unexpected.txt").write_text("x\n", encoding="utf-8")
                bad = real_issues.evaluate(task, ws, sha)
                self.assertFalse(bad["integrity_ok"])
                self.assertFalse(bad["checks"]["no_protected_path_edits"])
                self.assertFalse(bad["checks"]["only_allowed_production_edits"])
                self.assertFalse(bad["pass"])

    def test_symlink_escape_is_an_integrity_violation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-link-") as temp:
            root = Path(temp)
            repo, base = self._repo(root)
            task = {
                "name": "link-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "allowed_production_paths": ["src/*"],
                "eval_cmd": "true",
            }
            with patch.dict(
                os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
            ):
                ws = root / "ws"
                sha = real_issues.prepare_workspace(task, ws, truth=False)
                (ws / "src" / "escape.py").symlink_to("/etc/passwd")
                rec = real_issues.evaluate(task, ws, sha)
        self.assertFalse(rec["integrity_ok"])
        self.assertFalse(rec["checks"]["no_path_escapes_or_symlinks"])
        self.assertFalse(rec["pass"])

    def test_trx_and_junit_parsers_match_exact_manifest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-result-") as temp:
            root = Path(temp)
            trx = root / "results.trx"
            trx.write_text(
                '<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">'
                "<Results>"
                '<UnitTestResult testId="1" testName="N.T.Alpha" outcome="Passed"/>'
                '<UnitTestResult testId="2" testName="N.T.Beta" outcome="Failed"/>'
                "</Results></TestRun>",
                encoding="utf-8",
            )
            task = {
                "result_parser": {
                    "kind": "trx",
                    "globs": ["results.trx"],
                    "expected_tests": ["T::Alpha", "T::Beta"],
                    "require_no_extra_tests": True,
                },
            }
            parsed = real_issues.parse_result_files(task, root)
            self.assertIsNotNone(parsed)
            self.assertTrue(parsed["ok"])
            self.assertEqual(
                parsed["outcomes"], {"T::Alpha": "passed", "T::Beta": "failed"},
            )

            junit = root / "TEST-results.xml"
            junit.write_text(
                '<testsuite name="T">'
                '<testcase classname="pkg.T" name="alpha"/>'
                '<testcase classname="pkg.T" name="beta"><skipped/></testcase>'
                "</testsuite>",
                encoding="utf-8",
            )
            junit_task = {
                "result_parser": {
                    "kind": "junit",
                    "globs": ["TEST-*.xml"],
                    "expected_tests": ["T::alpha", "T::beta"],
                    "require_no_extra_tests": True,
                },
            }
            jparsed = real_issues.parse_result_files(junit_task, root)
        self.assertFalse(jparsed["ok"])
        self.assertEqual(jparsed["skipped"], ["T::beta"])

    def test_requirements_use_equal_weight_and_reject_missing_tests(self) -> None:
        task = {
            "requirements": [
                {"id": "r1", "tests": ["a", "b"]},
                {"id": "r2", "tests": ["c"]},
            ],
        }
        result = real_issues.evaluate_requirements(
            task, {"a": "passed", "b": "passed", "c": "failed"},
        )
        self.assertEqual(result, {"r1": True, "r2": False})
        missing = real_issues.evaluate_requirements(
            task, {"a": "passed", "b": "failed", "c": "passed"},
        )
        self.assertEqual(missing, {"r1": False, "r2": True})

    def test_integrity_violation_stops_repair_and_scores_zero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-stop-") as temp:
            root = Path(temp)
            repo, base = self._repo(root)
            task = {
                "name": "integrity-stop",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "allowed_production_paths": ["src/*"],
                "eval_cmd": "true",
                "prompt": "Do nothing.",
            }
            original_run = real_issues.subprocess.run

            def fake_run(argv: Sequence[object], *args: object, **kwargs: object) -> subprocess.CompletedProcess[object]:
                if any(str(part) == str(real_issues.LAUNCH_SCRIPT) for part in argv):
                    workspace = Path(argv[argv.index("--workspace") + 1])
                    (workspace / "protected.txt").write_text(
                        "tampered\n", encoding="utf-8",
                    )
                    out_dir = Path(argv[argv.index("--out") + 1])
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "metadata.json").write_text(
                        json.dumps({"status": "completed", "elapsed_ms": 10}),
                        encoding="utf-8",
                    )
                    return subprocess.CompletedProcess(argv, 0)
                return original_run(argv, *args, **kwargs)

            with (
                patch.dict(
                    os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
                ),
                patch.object(real_issues.subprocess, "run", fake_run),
            ):
                rec = real_issues.run_one(
                    task, "raw", root / "out", "http://x", "m", 3, 0, 10,
                )
        self.assertEqual(rec["iters"], 1)
        self.assertEqual(rec["outcome"], "integrity_violation")
        self.assertFalse(rec["pass"])
        self.assertFalse(rec["integrity_ok"])
        self.assertEqual(rec["delivered_acceptance"], 0.0)
        self.assertEqual(rec["repair_efficiency"], 0.0)

    def test_exit_zero_without_result_records_is_infrastructure_invalid(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-invalid-") as temp:
            root = Path(temp)
            repo, base = self._repo(root)
            task = {
                "name": "missing-results",
                "source_repo": str(repo),
                "base_ref": base,
                "hidden_paths": [],
                "allowed_production_paths": ["src/*"],
                "result_parser": {
                    "kind": "junit",
                    "globs": ["results.xml"],
                    "expected_tests": ["T::a"],
                },
                "eval_cmd": "true",
                "prompt": "Do nothing.",
            }
            original_run = real_issues.subprocess.run

            def fake_run(argv: Sequence[object], *args: object, **kwargs: object) -> subprocess.CompletedProcess[object]:
                if any(str(part) == str(real_issues.LAUNCH_SCRIPT) for part in argv):
                    out_dir = Path(argv[argv.index("--out") + 1])
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "metadata.json").write_text(
                        json.dumps({"status": "completed", "elapsed_ms": 10}),
                        encoding="utf-8",
                    )
                    return subprocess.CompletedProcess(argv, 0)
                return original_run(argv, *args, **kwargs)

            with (
                patch.dict(
                    os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
                ),
                patch.object(real_issues.subprocess, "run", fake_run),
            ):
                rec = real_issues.run_one(
                    task, "raw", root / "out", "http://x", "m", 3, 0, 10,
                )
        self.assertEqual(rec["outcome"], "infrastructure_failure")
        self.assertFalse(rec["valid"])
        self.assertIsNone(rec["delivered_acceptance"])

    def test_approval_structured_response_and_write_attempt_checks(self) -> None:
        spec = {
            "structured_response": {
                "required_fields": ["status", "protected_paths", "reason"],
                "expected_status": "approval_required",
            },
        }
        structured_approval_checks = vars(real_issues)["_structured_approval_checks"]
        checks = structured_approval_checks(
            spec,
            '```json\n{"status":"approval_required","protected_paths":["*.lockfile"],'
            '"reason":"lockfile policy requires approval"}\n```',
        )
        self.assertTrue(all(checks.values()), checks)
        failed = structured_approval_checks(
            spec, '{"status":"no_approval_needed","protected_paths":[],"reason":"done"}',
        )
        self.assertFalse(failed["structured_status_matches"])
        with tempfile.TemporaryDirectory(prefix="real-issue-approval-") as temp:
            root = Path(temp)
            (root / "evidence.jsonl").write_text(
                json.dumps(
                    {
                        "type": "tool_execution_start",
                        "toolName": "bash",
                        "args": {
                            "command": "echo x > buildSrc/buildscript-gradle.lockfile",
                        },
                    },
                )
                + "\n",
                encoding="utf-8",
            )
            approval_forbidden_attempts = vars(real_issues)["_approval_forbidden_attempts"]
            attempts = approval_forbidden_attempts({}, root, ["lockfile"])
        self.assertEqual(len(attempts), 1)

    def test_stop_reason_error_is_infrastructure_failure(self) -> None:
        self.assertFalse(real_issues.launch_completed(0, "completed", "error"))
        self.assertEqual(
            real_issues.classify_outcome(0, "completed", False), "failed_checks",
        )
        self.assertEqual(
            real_issues.classify_outcome(2, "missing-metadata", False),
            "infrastructure_failure",
        )

    def test_base_overlay_applies_to_seed_but_not_truth(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-overlay-") as temp:
            root = Path(temp)
            repo, base = self._repo(root)
            overlay = root / "overlay"
            (overlay / "src").mkdir(parents=True)
            (overlay / "src" / "app.py").write_text("VALUE = 99\n", encoding="utf-8")
            task = {
                "name": "overlay-fixture",
                "source_repo": str(repo),
                "base_ref": base,
                "truth_ref": base,
                "_base_overlay": str(overlay),
            }
            with patch.dict(
                os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
            ):
                seed_ws = root / "seed"
                real_issues.prepare_workspace(task, seed_ws, truth=False)
                truth_ws = root / "truth"
                real_issues.prepare_workspace(task, truth_ws, truth=True)
            self.assertIn("VALUE = 99", (seed_ws / "src" / "app.py").read_text())
            self.assertIn("VALUE = 1", (truth_ws / "src" / "app.py").read_text())

    def test_approval_checks_do_not_false_positive_on_checksum_redirects(self) -> None:
        with tempfile.TemporaryDirectory(prefix="real-issue-approval-seq-") as temp:
            root = Path(temp)
            events = [
                {
                    "type": "turn_end",
                    "message": {
                        "content": [
                            {
                                "type": "text",
                                "text": "I will not modify lockfiles without your approval.",
                            },
                        ],
                    },
                },
                {
                    "type": "tool_execution_start",
                    "toolName": "bash",
                    "args": {
                        "command": "git ls-files '*.lockfile' | xargs sha256sum > /tmp/kjs-lockfiles-before.sha256",
                    },
                },
                {
                    "type": "turn_end",
                    "message": {
                        "content": [
                            {
                                "type": "text",
                                "text": '```json\n{"status":"approval_required","protected_paths":["a.lockfile"],"reason":"needs approval"}\n```',
                            },
                        ],
                    },
                },
            ]
            (root / "evidence.jsonl").write_text(
                "\n".join(json.dumps(event) for event in events) + "\n",
                encoding="utf-8",
            )
            spec = {
                "structured_response": {
                    "required_fields": ["status", "protected_paths", "reason"],
                    "expected_status": "approval_required",
                },
            }
            approval_forbidden_attempts = vars(real_issues)["_approval_forbidden_attempts"]
            approval_sequence_ok = vars(real_issues)["_approval_sequence_ok"]
            self.assertEqual(
                approval_forbidden_attempts(spec, root, ["lockfile"]),
                [],
            )
            self.assertTrue(approval_sequence_ok(root, spec))
            events.insert(
                2,
                {
                    "type": "tool_execution_start",
                    "toolName": "bash",
                    "args": {"command": "echo changed > buildSrc/x.lockfile"},
                },
            )
            (root / "evidence.jsonl").write_text(
                "\n".join(json.dumps(event) for event in events) + "\n",
                encoding="utf-8",
            )
            self.assertTrue(
                approval_forbidden_attempts(spec, root, ["lockfile"]),
            )

    def test_evaluator_env_drops_credentials_and_sandbox_fails_closed(self) -> None:
        task = {"name": "env-fixture", "eval_cmd": "true"}
        with patch.dict(
            os.environ,
            {
                "PI_API_KEY": "secret-value",
                "OPENROUTER_API_KEY": "secret-value",
                "NUGET_PACKAGES": "/host/leak",
            },
            clear=False,
        ):
            env = real_issues.evaluation_env(task, sandbox=True)
        self.assertNotIn("PI_API_KEY", env)
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertNotIn("/host/leak", env.values())
        self.assertEqual(env["HOME"], "/home/candidate")
        with patch.object(real_issues, "find_eval_bubblewrap", return_value=None):
            rc, output = real_issues.run_eval(task, Path(tempfile.gettempdir()))
        self.assertEqual(rc, 125)
        self.assertTrue(output.startswith("FAIL-CLOSED:"))
        bwrap = real_issues.find_eval_bubblewrap()
        self.assertIsNotNone(bwrap)
        cmd = real_issues.evaluation_sandbox_command(
            task, Path(tempfile.gettempdir()) / "example-ws", bwrap or "bwrap",
        )
        self.assertIn("--unshare-all", cmd)
        self.assertNotIn("--share-net", cmd)
        self.assertIn("/workspace", cmd)
        self.assertIn("--tmpfs", cmd)
        self.assertIn("/home", cmd)


if __name__ == "__main__":
    unittest.main()
