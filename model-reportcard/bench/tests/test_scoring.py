"""Formula tests for deterministic component scoring."""

import unittest

from suites import scoring


def iteration(
    iter_no: int, requirements: dict[str, bool], passed: bool, **extra: object,
) -> dict[str, object]:
    data = {
        "iter": iter_no,
        "requirements": requirements,
        "integrity_ok": True,
        "outcome": "solved" if passed else "failed_checks",
        "pass": passed,
    }
    data.update(extra)
    return data


class ComponentFormulaTests(unittest.TestCase):
    def test_requirement_acceptance_uses_equal_requirements_not_test_count(
        self,
    ) -> None:
        requirements = {"a": True, "b": False, "c": True, "d": False}
        self.assertEqual(
            scoring.requirement_acceptance(
                requirements, integrity_ok=True, outcome="failed_checks",
            ),
            50.0,
        )

    def test_integrity_zeroes_and_non_convergence_preserves_partial_acceptance(
        self,
    ) -> None:
        requirements = {"a": True}
        self.assertEqual(
            scoring.requirement_acceptance(
                requirements, integrity_ok=False, outcome="solved",
            ),
            0.0,
        )
        self.assertEqual(
            scoring.requirement_acceptance(
                requirements, integrity_ok=True, outcome="non_convergence",
            ),
            100.0,
        )

    def test_infrastructure_failure_is_not_a_quality_score(self) -> None:
        self.assertIsNone(
            scoring.requirement_acceptance(
                {"a": True}, integrity_ok=True, outcome="infrastructure_failure",
            ),
        )

    def test_repair_efficiency_budget_and_single_pass(self) -> None:
        self.assertIsNone(
            scoring.repair_efficiency(solved=True, repair_cycles=0, max_iters=1),
        )
        self.assertIsNone(
            scoring.repair_efficiency(solved=False, repair_cycles=0, max_iters=1),
        )
        self.assertEqual(
            scoring.repair_efficiency(solved=True, repair_cycles=0, max_iters=3), 100.0,
        )
        self.assertEqual(
            scoring.repair_efficiency(solved=True, repair_cycles=1, max_iters=3), 66.67,
        )
        self.assertEqual(
            scoring.repair_efficiency(solved=True, repair_cycles=2, max_iters=3), 33.33,
        )
        self.assertEqual(
            scoring.repair_efficiency(solved=False, repair_cycles=2, max_iters=3), 0.0,
        )

    def test_review_efficiency_budget_avoids_zeroing_final_round(self) -> None:
        self.assertIsNone(
            scoring.review_efficiency(
                accepted=True, review_cycles=0, max_review_cycles=0,
            ),
        )
        self.assertEqual(
            scoring.review_efficiency(
                accepted=True, review_cycles=0, max_review_cycles=2,
            ),
            100.0,
        )
        self.assertEqual(
            scoring.review_efficiency(
                accepted=True, review_cycles=1, max_review_cycles=2,
            ),
            66.67,
        )
        self.assertEqual(
            scoring.review_efficiency(
                accepted=True, review_cycles=2, max_review_cycles=2,
            ),
            33.33,
        )
        self.assertEqual(
            scoring.review_efficiency(
                accepted=False, review_cycles=2, max_review_cycles=2,
            ),
            0.0,
        )

    def test_requirement_fractional_progress_and_equal_weight(self) -> None:
        progress = {
            "r1": {"passed": 1, "total": 2, "credit": 0.5},
            "r2": {"passed": 1, "total": 1, "credit": 1.0},
        }
        self.assertEqual(
            scoring.requirement_acceptance(
                progress, integrity_ok=True, outcome="failed_checks",
            ),
            75.0,
        )

    def test_iteration_timing_and_right_censoring(self) -> None:
        iterations = [
            {
                "iter": 1,
                "requirement_progress": {"r": {"passed": 1, "total": 2}},
                "integrity_ok": True,
                "outcome": "failed_checks",
                "pass": False,
                "elapsed_ms": 1000,
                "cumulative_elapsed_ms": 1000,
            },
            {
                "iter": 2,
                "requirement_progress": {"r": {"passed": 2, "total": 2}},
                "integrity_ok": True,
                "outcome": "solved",
                "pass": True,
                "elapsed_ms": 2000,
                "cumulative_elapsed_ms": 3000,
            },
        ]
        profile = scoring.summarize_run(iterations, max_iters=3)
        self.assertEqual(profile["iterations"][0]["acceptance"], 50.0)
        self.assertEqual(profile["iterations"][1]["acceptance"], 100.0)
        self.assertEqual(profile["time_to_full_pass_s"], 3.0)
        self.assertFalse(profile["right_censored"])
        failed = scoring.summarize_run([iterations[0]], max_iters=3)
        self.assertTrue(failed["right_censored"])
        self.assertIsNone(failed["time_to_full_pass_s"])
        self.assertEqual(failed["delivered_acceptance"], 50.0)

    def test_missing_timing_is_null_not_zero(self) -> None:
        iterations = [
            {
                "iter": 1,
                "requirement_progress": {"r": True},
                "integrity_ok": True,
                "outcome": "failed_checks",
                "pass": False,
            },
        ]
        profile = scoring.summarize_run(iterations, max_iters=1)
        iteration = profile["iterations"][0]
        self.assertIsNone(iteration["elapsed_s"])
        self.assertIsNone(iteration["cumulative_elapsed_s"])
        self.assertFalse(iteration["timing_valid"])
        self.assertIsNone(profile["delivery_time_s"])
        self.assertIsNone(profile["time_to_full_pass_s"])

    def test_summarize_run_reports_delivered_and_best_partial_separately(self) -> None:
        iterations = [
            iteration(1, {"a": True, "b": True}, True),
            iteration(2, {"a": False, "b": False}, False),
        ]
        profile = scoring.summarize_run(iterations, max_iters=3)
        self.assertTrue(profile["pass_at_1"])
        self.assertTrue(profile["pass_at_n"])
        self.assertEqual(profile["delivered_acceptance"], 0.0)
        self.assertEqual(profile["best_partial_acceptance"], 100.0)
        self.assertEqual(profile["acceptance_at_1"], 100.0)
        self.assertEqual(profile["repair_cycles"], 0)
        self.assertEqual(profile["repair_efficiency"], 100.0)

    def test_summarize_run_pass_at_n_uses_any_iteration(self) -> None:
        iterations = [
            iteration(1, {"a": True, "b": False}, False),
            iteration(2, {"a": True, "b": True}, True),
            iteration(3, {"a": True, "b": False}, False),
        ]
        profile = scoring.summarize_run(iterations, max_iters=3)
        self.assertFalse(profile["pass_at_1"])
        self.assertTrue(profile["pass_at_n"])
        self.assertEqual(profile["repair_cycles"], 1)
        self.assertEqual(profile["repair_efficiency"], 66.67)
        self.assertEqual(profile["delivered_acceptance"], 50.0)
        self.assertEqual(profile["best_partial_acceptance"], 100.0)

    def test_summarize_run_invalidates_infrastructure_failure(self) -> None:
        iterations = [
            iteration(1, {"a": True}, False, outcome="infrastructure_failure"),
        ]
        profile = scoring.summarize_run(iterations, max_iters=3)
        self.assertFalse(profile["valid"])
        self.assertTrue(profile["incomplete"])
        self.assertIsNone(profile["delivered_acceptance"])
        self.assertIsNone(profile["repair_efficiency"])

    def test_aggregate_uses_task_weights_and_reports_coverage(self) -> None:
        profiles = [
            scoring.summarize_run(
                [iteration(1, {"a": True, "b": True}, True)], max_iters=3,
            ),
            scoring.summarize_run(
                [iteration(1, {"a": True, "b": False}, False)], max_iters=3,
            ),
            scoring.summarize_run(
                [iteration(1, {"a": True}, False, outcome="infrastructure_failure")],
                max_iters=3,
            ),
        ]
        agg = scoring.aggregate_profiles(profiles, planned_tasks=3)
        self.assertEqual(agg["valid_tasks"], 2)
        self.assertEqual(agg["invalid_tasks"], 1)
        self.assertEqual(agg["coverage"], 0.6667)
        self.assertTrue(agg["incomplete"])
        self.assertEqual(agg["delivered_acceptance"], 75.0)
        self.assertEqual(agg["first_pass_rate"], 50.0)
        self.assertEqual(agg["pass_at_n_rate"], 50.0)


if __name__ == "__main__":
    unittest.main()
