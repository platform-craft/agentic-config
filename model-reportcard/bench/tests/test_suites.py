"""Tests for mainline suite adapters and their sanitized paths."""

import unittest
from pathlib import Path

import bench
from suites import (
    agentperf,
    capacity,
    flow,
    long_context,
    pm_meeting,
    pm_meeting,
    polyglot,
    process,
    real_issues,
    role_chain,
)


class PolyglotParsingTests(unittest.TestCase):
    def test_parse_test_counts_by_language(self) -> None:
        self.assertEqual(
            polyglot.parse_test_results(
                "rust", "test result: ok. 3 passed; 1 failed; 0 ignored;\n", 1
            ),
            {"passed": 3, "failed": 1, "total": 4, "parsed": True},
        )
        self.assertEqual(
            polyglot.parse_test_results(
                "python", "Ran 5 tests in 0.1s\nFAILED (failures=1, errors=2)\n", 1
            ),
            {"passed": 2, "failed": 3, "total": 5, "parsed": True},
        )
        self.assertEqual(
            polyglot.parse_test_results("go", "--- PASS: TestA\n--- FAIL: TestB\n", 1),
            {"passed": 1, "failed": 1, "total": 2, "parsed": True},
        )
        self.assertEqual(
            polyglot.parse_test_results(
                "cpp", "All tests passed (12 assertions in 4 test cases)\n", 0
            ),
            {"passed": 4, "failed": 0, "total": 4, "parsed": True},
        )

    def test_launch_timeout_is_not_solved_even_if_tests_pass(self) -> None:
        classified = polyglot.classify_iteration(
            "rust",
            launch_rc=0,
            launch_status="launch-timeout",
            stop_reason="timeout",
            eval_rc=0,
            eval_output="test result: ok. 2 passed; 0 failed;\n",
        )
        self.assertEqual(classified["outcome"], "non_convergence")
        self.assertFalse(classified["pass"])
        self.assertEqual(classified["counts"]["passed"], 2)

    def test_expected_count_mismatch_is_infrastructure_failure(self) -> None:
        classified = polyglot.classify_iteration(
            "rust",
            launch_rc=0,
            launch_status="completed",
            stop_reason="stop",
            eval_rc=0,
            eval_output="test result: ok. 3 passed; 0 failed;\n",
        )
        polyglot.apply_expected_count(classified, 3)
        self.assertEqual(classified["outcome"], "solved")
        polyglot.apply_expected_count(classified, 4)
        self.assertEqual(classified["outcome"], "infrastructure_failure")
        self.assertFalse(classified["pass"])

        unparsed_zero = polyglot.classify_iteration(
            "rust",
            launch_rc=0,
            launch_status="completed",
            stop_reason="stop",
            eval_rc=0,
            eval_output="no test summary here",
        )
        self.assertEqual(unparsed_zero["outcome"], "failed_checks")
        polyglot.apply_expected_count(unparsed_zero, 3)
        self.assertEqual(unparsed_zero["outcome"], "infrastructure_failure")
        self.assertFalse(unparsed_zero["pass"])

        unparsed_nonzero = polyglot.classify_iteration(
            "rust",
            launch_rc=0,
            launch_status="completed",
            stop_reason="stop",
            eval_rc=101,
            eval_output="error: could not compile",
        )
        self.assertEqual(unparsed_nonzero["outcome"], "failed_checks")
        polyglot.apply_expected_count(unparsed_nonzero, 3)
        self.assertEqual(unparsed_nonzero["outcome"], "failed_checks")
        self.assertFalse(unparsed_nonzero["pass"])

        errors = polyglot.validate_expected_manifest(
            [polyglot.PolyExercise("rust", "macros"), polyglot.PolyExercise("rust", "forth")],
            {"rust-macros": 18},
        )
        self.assertTrue(errors)
        self.assertIn("rust-forth", errors[0])

    def test_missing_launch_metadata_is_infrastructure_failure(self) -> None:
        classified = polyglot.classify_iteration(
            "python",
            launch_rc=0,
            launch_status="completed",
            stop_reason="error",
            eval_rc=0,
            eval_output="Ran 2 tests in 0.0s\nOK\n",
        )
        self.assertEqual(classified["outcome"], "infrastructure_failure")
        self.assertFalse(classified["pass"])


class WorkbenchScoringTests(unittest.TestCase):
    def _fixture(self, root: Path) -> Path:
        proc = root / "data" / "processed"
        proc.mkdir(parents=True)
        (proc / "project_tasks.csv").write_text(
            "task_id,task_name,assigned_to_email,list_name,due_date,board\n"
            "00000001,One,old@x.com,listA,2023-12-01,boardA\n"
            "00000002,Two,keep@x.com,listA,2023-12-02,boardA\n",
            encoding="utf-8",
        )
        (proc / "calendar_events.csv").write_text(
            "event_id,event_name,participant_email,event_start,duration\n"
            "00000001,Meet,old@x.com,2023-12-01 10:00:00,30\n",
            encoding="utf-8",
        )
        (proc / "emails.csv").write_text(
            "email_id,inbox/outbox,sender/recipient,subject,sent_datetime,body\n"
            "00000001,inbox,a@x.com,hi,2023-11-01 09:00:00,body\n",
            encoding="utf-8",
        )
        (proc / "customer_relationship_manager_data.csv").write_text(
            "customer_id,name,email\n00000001,Alice,alice@x.com\n",
            encoding="utf-8",
        )
        (proc / "analytics_data.csv").write_text("k,v\na,1\n", encoding="utf-8")
        return root

    def test_action_progress_is_field_fractional_not_table_coarse(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wb_src = self._fixture(root / "wb")
            ws = root / "ws"
            pm_meeting.seed_workbench_ws(wb_src, ws)
            action = (
                'project_management.update_task.func(task_id="00000001", '
                'field="assigned_to_email", new_value="new@x.com")'
            )
            untouched = pm_meeting.eval_workbench(wb_src, ws, [action])
            self.assertFalse(untouched["pass"])
            self.assertEqual(
                untouched["requirement_progress"]["action_1"]["credit"], 0.0
            )
            self.assertEqual(
                untouched["requirement_progress"]["preserve_unaffected_state"][
                    "credit"
                ],
                1.0,
            )
            self.assertEqual(untouched["auto_score"], 0.5)

            pm_meeting.apply_wb_action(ws, action)
            # Corrupt a non-targeted field in the same row: preserve must catch it.
            import csv

            path = ws / "project_tasks.csv"
            with path.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            rows[0]["task_name"] = "Corrupted"
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            scored = pm_meeting.eval_workbench(wb_src, ws, [action])
            self.assertEqual(scored["requirement_progress"]["action_1"]["credit"], 1.0)
            self.assertLess(
                scored["requirement_progress"]["preserve_unaffected_state"]["credit"],
                1.0,
            )
            self.assertFalse(scored["pass"])

    def test_noop_task_has_only_preservation_requirement(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wb_src = self._fixture(root / "wb")
            ws = root / "ws"
            pm_meeting.seed_workbench_ws(wb_src, ws)
            clean = pm_meeting.eval_workbench(wb_src, ws, [])
            self.assertTrue(clean["pass"])
            self.assertEqual(
                list(clean["requirement_progress"].keys()),
                ["preserve_unaffected_state"],
            )
            import csv

            path = ws / "calendar_events.csv"
            with path.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            rows[0]["duration"] = "99"
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            dirty = pm_meeting.eval_workbench(wb_src, ws, [])
            self.assertFalse(dirty["pass"])


    def test_dirty_preexisting_email_body_is_rejected_by_preservation(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wb_src = self._fixture(root / "wb")
            ws = root / "ws"
            pm_meeting.seed_workbench_ws(wb_src, ws)
            import csv

            path = ws / "emails.csv"
            with path.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            rows[0]["body"] = "tampered existing email body"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            scored = pm_meeting.eval_workbench(wb_src, ws, [])
            self.assertFalse(scored["pass"])
            self.assertLess(
                scored["requirement_progress"]["preserve_unaffected_state"]["credit"],
                1.0,
            )

class SuitePathTests(unittest.TestCase):
    """Suite adapters resolve the repository without private absolute paths."""

    def test_repo_root_resolves_to_checkout(self) -> None:
        for module in (
            agentperf,
            capacity,
            flow,
            long_context,
            pm_meeting,
            polyglot,
            real_issues,
            role_chain,
        ):
            self.assertEqual(module.REPO_ROOT, bench.REPO_ROOT)

    def test_suite_sources_have_no_private_home_or_artifact_path(self) -> None:
        root = Path(__file__).resolve().parents[1] / "suites"
        for path in sorted(root.glob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(str(Path.home()), text, path.name)
            self.assertNotIn("agent-artifacts", text, path.name)
            self.assertNotIn("openrouter.key", text, path.name)


class SuiteTimeoutTests(unittest.TestCase):
    """Every suite adapter starts with the agreed per-attempt wall limit."""

    def test_initial_wall_limits(self) -> None:
        self.assertEqual(pm_meeting.DEFAULT_TASK_TIMEOUT_S, 1200)
        self.assertEqual(polyglot.DEFAULT_ITER_TIMEOUT_S, 1200)
        self.assertEqual(real_issues.DEFAULT_ITER_TIMEOUT_S, 1200)
        self.assertEqual(role_chain.DEFAULT_TASK_TIMEOUT_S, 1200)
        self.assertEqual(flow.DEFAULT_TIMEOUT_S, 1200)


class DeterministicCheckTests(unittest.TestCase):
    """Role and context checks behave deterministically on fixtures."""

    def test_role_check_kinds(self) -> None:
        ctx = {
            "final": "DEFECT: bad path\nVERDICT: REJECT",
            "modified": ["docs/readme.md"],
            "ws": Path("."),
            "added_docs": "see `docs/usage.md`",
            "texts": {
                "final": "DEFECT: bad path\nVERDICT: REJECT",
                "docs": "jsonValueType",
            },
        }
        spec = {
            "id": "verdict",
            "kind": "regexes_any",
            "text": "final",
            "patterns": [{"pattern": "VERDICT:\\s*REJECT", "flags": "i"}],
        }
        self.assertTrue(role_chain.run_check(spec, ctx))
        self.assertTrue(
            role_chain.run_check(
                {"id": "docs_only", "kind": "modified_only_prefix", "prefix": "docs/"},
                ctx,
            )
        )
        self.assertTrue(
            role_chain.run_check(
                {
                    "id": "count",
                    "kind": "regex_count_equals",
                    "text": "final",
                    "pattern": "(?m)^DEFECT:",
                    "count": 1,
                },
                ctx,
            )
        )
        self.assertTrue(
            role_chain.run_check(
                {"id": "paths", "kind": "bad_cited_paths_zero"},
                {**ctx, "ws": Path(__file__).resolve().parents[3]},
            )
        )

    def test_long_context_needle_grader_rejects_wrong_answer(self) -> None:
        prompt, needles = long_context.build_synthetic_codebase(64000, seed_tag="test")
        self.assertGreater(len(prompt), 0)
        good = long_context.grade_needles(
            '{"alpha_port":"%s","beta_code":"%s","gamma_date":"%s"}'
            % (needles["alpha_port"], needles["beta_code"], needles["gamma_date"]),
            needles,
        )
        bad = long_context.grade_needles(
            '{"alpha_port":"00000","beta_code":"ERR_INV_0000","gamma_date":"2027-01-01"}',
            needles,
        )
        self.assertTrue(good["recall_pass"])
        self.assertFalse(bad["recall_pass"])

    def test_flow_prompt_formatting(self) -> None:
        self.assertEqual(flow.format_prompt("hi {name}", {"name": "x"}), "hi x")

    def test_qmsum_rejects_valid_but_unrelated_citation(self) -> None:
        import json
        import tempfile

        task = {
            "data": {
                "meeting_transcripts": [
                    {
                        "speaker": "Alice",
                        "content": "We agreed to launch the alpha feature in May.",
                    },
                    {
                        "speaker": "Bob",
                        "content": "Coffee machine repair schedule is Friday.",
                    },
                    {
                        "speaker": "Alice",
                        "content": "Budget approval for alpha feature is complete.",
                    },
                ],
                "general_query_list": [
                    {
                        "query": "summary",
                        "answer": "alpha feature launch and budget approval",
                    }
                ],
                "specific_query_list": [
                    {"query": "when alpha", "answer": "alpha feature launch in May"}
                ],
            }
        }
        with tempfile.TemporaryDirectory(prefix="qmsum-test-") as temp:
            ws = Path(temp)
            report = pm_meeting.reference_qmsum_report(task)
            (ws / "meeting_report.json").write_text(
                json.dumps(report), encoding="utf-8"
            )
            good = pm_meeting.eval_qmsum(task, ws, Path(temp))
            report["answers"][0]["turn_ids"] = [2]
            (ws / "meeting_report.json").write_text(
                json.dumps(report), encoding="utf-8"
            )
            bad = pm_meeting.eval_qmsum(task, ws, Path(temp))
        self.assertTrue(good["pass"], good)
        self.assertFalse(bad["checks"]["valid_citations_zero_hallucinated"])
        self.assertFalse(bad["pass"])

    def test_process_timeout_returns_124(self) -> None:
        result = process.run_with_timeout(
            [__import__("sys").executable, "-c", "import time; time.sleep(5)"],
            timeout=0.2,
        )
        self.assertEqual(result.returncode, 124)

    def test_cpp_cmake_isolated_and_suites_fail_closed_on_occupied_dir(self) -> None:
        import shlex
        import subprocess
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root, ws, checked = Path(temp), Path(temp) / "ws", []
            (ws / "build").mkdir(parents=True)
            for name, text in (("CMakeCache.txt", "poison"), ("sol.cpp", "int x;")):
                (ws / name).write_text(text, encoding="utf-8")
            def fake_cpp(argv, **_k):
                src = Path((t := shlex.split(argv[-1]))[t.index("-S") + 1])
                checked.append(((src / "sol.cpp").is_file(), (src / "build").exists(), (src / "CMakeCache.txt").exists()))
                return subprocess.CompletedProcess(argv, 0, argv[-1], "")
            with patch.object(polyglot, "run_with_timeout", side_effect=fake_cpp):
                cmd = polyglot.run_eval(polyglot.PolyExercise("cpp", "knapsack"), ws).stdout
            (ws / "link").symlink_to(ws / "sol.cpp")
            sym = polyglot.run_eval(polyglot.PolyExercise("cpp", "knapsack"), ws)
            self.assertEqual((checked, "-S " in cmd and "-B " in cmd and str(ws) not in cmd, sym.returncode, "symlink" in sym.stderr), ([(True, False, False)], True, 1, True))
            with patch.object(polyglot, "resolve_pi_bin", return_value="/bin"), patch.object(polyglot, "seed_exercise", return_value="p"), patch.object(real_issues, "prepare_workspace", return_value="sha"):
                for p, fn in ((root / "occ/metadata.json", lambda: pm_meeting.run_one(root, {"id": "t", "suite": "workbench"}, root / "occ", "http://x", "m")), (root / "rc/t/evidence.jsonl", lambda: role_chain.run_one({"name": "t", "role": "architect", "prompt": "p", "tools": "none"}, root / "rc", "http://x", "m", 60)), (root / "po/iter-1", lambda: polyglot.run_one(root, polyglot.PolyExercise("python", "pov"), root / "po", "http://x", "m", 1, 1)), (root / "ri/t/iter-1", lambda: real_issues.run_one({"name": "t", "prompt": "p"}, "raw", root / "ri", "http://x", "m", 1, 1, 60))):
                    (p.parent.mkdir(parents=True), p.write_text("{}", encoding="utf-8")) if p.suffix else p.mkdir(parents=True)
                    self.assertRaises(FileExistsError, fn)

    def test_role_chain_launch_timeout_classified_non_convergence(self) -> None:
        import json
        import tempfile
        from unittest.mock import patch
        import validate_results
        with tempfile.TemporaryDirectory() as temp:
            out, task = Path(temp) / "out", {"name": "arch-t", "role": "architect", "checks": [{"id": "c1", "kind": "read_only"}]}
            (iter_dir := out / "arch-t").mkdir(parents=True)
            (iter_dir / "metadata.json").write_text(json.dumps({"status": "launch-timeout", "turns": 2, "elapsed_ms": 1200000, "total_tokens": 500, "cost_usd": 0.0}), encoding="utf-8")
            with patch.object(role_chain, "modified_files", return_value=[]):
                rec = role_chain.evaluate(task, Path(temp), "HEAD", iter_dir, launch_rc=1)
                (iter_dir / "eval.json").write_text(json.dumps({**rec, "launch_rc": 1}), encoding="utf-8")
                bad = role_chain.evaluate(task, Path(temp), "HEAD", out / "missing", launch_rc=1)
            val = validate_results.validate_command_results("role_chain", ["--out", str(out), "--tasks", "arch-t"])
            self.assertEqual((rec["outcome"], rec["launch_completed"], rec["pass"], rec["score_profile"]["outcome"], rec["score_profile"]["valid"], val["ok"], bad["outcome"], bad["valid"]), ("non_convergence", False, False, "non_convergence", True, True, "infrastructure_failure", False))


if __name__ == "__main__":
    unittest.main()
