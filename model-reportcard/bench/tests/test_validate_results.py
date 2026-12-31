"""Tests for fail-closed suite result validation."""

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import validate_results


def write_eval(root: Path, task: str, **profile_overrides: object) -> None:
    profile = {
        "schema_version": 2,
        "valid": True,
        "incomplete": False,
        "outcome": "failed_checks",
        "delivered_acceptance": 50.0,
    }
    profile.update(profile_overrides)
    path = root / task / "eval.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"task": task, "score_profile": profile}), encoding="utf-8",
    )


class ValidateResultsTests(unittest.TestCase):
    def test_quality_suite_requires_exact_valid_schema_v2_records(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            argv = [
                "cmd",
                "--tasks",
                "csharp-utils-sql-cache",
                "--out",
                str(out),
            ]
            missing = validate_results.validate_command_results("real_issues", argv)
            self.assertFalse(missing["ok"])
            self.assertTrue(any("missing eval.json" in e for e in missing["errors"]))

            write_eval(
                out,
                "csharp-utils-sql-cache",
                outcome="non_convergence",
                delivered_acceptance=25.0,
            )
            ok = validate_results.validate_command_results("real_issues", argv)
            self.assertTrue(ok["ok"], ok)

            write_eval(
                out,
                "csharp-utils-sql-cache",
                valid=False,
                incomplete=True,
                outcome="infrastructure_failure",
                delivered_acceptance=None,
            )
            invalid = validate_results.validate_command_results("real_issues", argv)
            self.assertFalse(invalid["ok"])
            self.assertTrue(
                any("infrastructure-invalid" in e for e in invalid["errors"]),
            )

            write_eval(out, "csharp-utils-sql-cache", schema_version=1)
            old = validate_results.validate_command_results("real_issues", argv)
            self.assertFalse(old["ok"])
            self.assertTrue(any("schema_version" in e for e in old["errors"]))

            write_eval(out, "csharp-utils-sql-cache")
            write_eval(out, "extra-task")
            extra = validate_results.validate_command_results("real_issues", argv)
            self.assertFalse(extra["ok"])
            self.assertTrue(any("unexpected/duplicate" in e for e in extra["errors"]))

    def test_agentperf_requires_168_of_168_turns(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "agentperf"
            out.mkdir()
            argv = ["cmd", "--concurrency", "1", "--out", str(out)]
            missing = validate_results.validate_command_results("agentperf", argv)
            self.assertFalse(missing["ok"])

            summary = {
                "valid": True,
                "turns_total": 168,
                "turns_ok": 168,
                "tasks": [{"task_id": f"t{i}"} for i in range(8)],
            }
            (out / "agentperf-c1.json").write_text(json.dumps(summary))
            self.assertTrue(
                validate_results.validate_command_results("agentperf", argv)["ok"],
            )
            summary["turns_ok"] = 167
            summary["valid"] = False
            (out / "agentperf-c1.json").write_text(json.dumps(summary))
            bad = validate_results.validate_command_results("agentperf", argv)
            self.assertFalse(bad["ok"])
            self.assertTrue(any("turns_ok" in e for e in bad["errors"]))


def flow_doc(*, accepted: bool = False, **over: object) -> dict[str, Any]:
    count = int(over.pop("iters", 2 if accepted else 1))
    outcome = over.pop("outcome", "solved" if accepted else "failed_checks")
    launch = {
        "launch_rc": over.pop("launch_rc", 0),
        "launch_status": over.pop("launch_status", "completed"),
        "launch_completed": over.pop("launch_completed", True),
    }
    history = [
        {"iter": i, "attempt_accepted": accepted and i == count, **launch}
        for i in range(1, count + 1)
    ]
    return (
        {
            "valid": True,
            "incomplete": False,
            "outcome": outcome,
            "accepted": accepted,
            "iters": count,
            "review_cycles": 1,
            "infrastructure_failures": [],
            "stages": [],
            "iteration_history": history,
            **launch,
            "score_profile": {
                "schema_version": 2,
                "valid": True,
                "incomplete": False,
                "outcome": outcome,
                "task_kind": "flow",
                "delivered_acceptance": over.pop(
                    "delivered_acceptance", 100.0 if accepted else 50.0,
                ),
            },
        }
        | {"pass": accepted}
        | over
    )


def write_review(out: Path, parts: tuple[str, ...], doc: dict[str, object]) -> None:
    (path := out.joinpath(*parts)).parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


def stage(
    name: str,
    round_no: int,
    decision: str | None,
    attempt: int | None = None,
    status: str = "completed",
    **over: object,
) -> dict[str, object]:
    return {
        "name": name,
        "phase": "review",
        "round": round_no,
        "decision": decision,
        "attempt": round_no if attempt is None else attempt,
        "status": status,
        "launch_rc": 0,
        "stop_reason": "stop",
        "terminal_reason": "stop",
    } | over


class ReviewedSuiteTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"
        names = {
            "full": ("reviewer", "documenter"),
            "two-gate": ("reviewer", "architect-review"),
            "lean": (),
        }
        variants = {
            k: {"review_stages": [{"name": n} for n in v]}
            for k, v in names.items()
        }
        self.config = Path(tmp.name) / "flow.json"
        self.config.write_text(
            json.dumps({"scenarios": {"sc": {"variants": variants}}}),
        )

    def check(self, variant: str = "full") -> dict[str, Any]:
        argv = [
            "cmd",
            "--config",
            str(self.config),
            "--scenario",
            "sc",
            "--variant",
            variant,
            "--out",
            str(self.out),
        ]
        return validate_results.validate_command_results("flow", argv)

    def role_doc(self, task: str = "task-a") -> list[str]:
        doc = flow_doc(task=task)
        doc["score_profile"]["task_kind"] = "role_chain"
        write_review(self.out, (task, "eval.json"), doc)
        return ["cmd", "--tasks", task, "--out", str(self.out)]

    def assert_case(self, result: dict[str, Any], *needles: str) -> None:
        errors = result["errors"]
        self.assertEqual(result["ok"], not needles, " ".join(errors))
        self.assertTrue(all(n in " ".join(errors) for n in needles), errors)

    def test_producer_layout_and_reviewed_records(self) -> None:
        task, validate = "task-a", validate_results.validate_command_results
        argv = self.role_doc(task)
        good = validate("role_chain", argv)
        bad = validate("approval", argv)
        other = validate("approval", ["cmd", "--tasks", "other", "--out", str(self.out)])
        self.assertEqual((good["ok"], bad["ok"], other["ok"]), (True, False, False))
        self.assertIn("task_kind", " ".join(bad["errors"]))

        def doc(**over: object) -> dict[str, Any]:
            result = flow_doc(task=task, **over)
            result["score_profile"]["task_kind"] = "role_chain"
            return result

        no_launch = doc()
        del no_launch["launch_completed"]
        top_invalid = doc(valid=False)
        top_invalid["score_profile"]["valid"] = True
        timeout = doc(
            outcome="solved",
            delivered_acceptance=100.0,
            launch_rc=124,
            launch_status="launch-timeout",
            launch_completed=False,
        )
        bad_status = doc(launch_status=[])
        conflict = doc(
            outcome="solved", **{"pass": False, "delivered_acceptance": 101.0},
        )
        no_outcome = doc(outcome="solved", delivered_acceptance=100.0)
        del no_outcome["outcome"]
        cases = (
            (no_launch, ()),
            (top_invalid, ("top-level valid",)),
            (timeout, ("launch",)),
            (bad_status, ("launch",)),
            (conflict, ("contradicts", "finite percent")),
            (no_outcome, ("contradicts",)),
            (doc(launch_rc=False), ("launch",)),
            (doc(launch_rc=0.0), ("launch",)),
        )
        for record, needles in cases:
            write_review(self.out, (task, "eval.json"), record)
            self.assert_case(validate("role_chain", argv), *needles)

    def test_flow_layout_and_decision_proof(self) -> None:
        path = ("sc", "two-gate", "eval.json")
        base: dict[str, object] = {"task": "sc", "variant": "two-gate", "review_cycles": 2}
        names = ("reviewer", "architect-review")
        approve = [stage(n, 2, "approve") for n in names]
        bad_stages: tuple[dict[str, object], ...] = (
            {"status": []},
            {"status": {}},
            {"launch_rc": False},
            {"launch_rc": 0.0},
            {"attempt": 2.0},
            {"stop_reason": None},
            {"terminal_reason": None},
        )
        cases = (
            ([*approve, stage("documenter", 2, "unclear"), stage("reviewer", 1, "return")], ()),
            (approve[:1], ("architect-review",)),
            ([approve[0], stage("architect-review", 2, "return")], ("decision",)),
            (approve[::-1], ("decision",)),
            ([stage(name, 1, "approve", 2) for name in names], ("decision",)),
            *(
                ([stage(name, 2, "approve", **bad) for name in names], ("decision",))
                for bad in bad_stages
            ),
        )
        for stages, needles in cases:
            write_review(self.out, path, flow_doc(accepted=True, **base, stages=stages))
            self.assert_case(self.check("two-gate"), *needles)
        missing = flow_doc(accepted=True, task="sc", variant="two-gate", stages=approve)
        missing.pop("review_cycles")
        for item in missing["stages"]:
            item.pop("round")
        write_review(self.out, path, missing)
        self.assert_case(self.check("two-gate"), "review_cycles")
        legacy = flow_doc(
            accepted=True,
            task="sc",
            variant="full",
            iters=1,
            review_cycles=1,
            stages=[stage("reviewer", 1, None)],
        )
        write_review(self.out, ("sc", "full", "eval.json"), legacy)
        self.assert_case(self.check(), "decision")

    def test_flow_path_config_and_lean(self) -> None:
        full = ("sc", "full", "eval.json")
        write_review(self.out, full, flow_doc(task="sc", variant="full"))
        result = self.check()
        self.assertEqual(
            (result["ok"], result["path"]),
            (True, str((self.out / "sc" / "full" / "eval.json").resolve())),
        )
        cfg = json.loads(self.config.read_text())
        variant = cfg["scenarios"]["sc"]["variants"]["full"]

        def set_stages(stages: object) -> None:
            variant["review_stages"] = stages
            self.config.write_text(json.dumps(cfg))

        for stages, needle in ((0, "flow config"), ([{"name": "reviewer"}], "history")):
            set_stages(stages)
            doc = flow_doc(
                accepted=True,
                task="sc",
                variant="full",
                review_cycles=1,
                stages=[stage("reviewer", 1, "approve", 2)],
            )
            write_review(
                self.out,
                full,
                doc | ({"iteration_history": None} if needle == "history" else {}),
            )
            self.assert_case(self.check(), needle)
        set_stages([{"name": "reviewer"}, {"name": "documenter"}])
        write_review(
            self.out,
            ("sc", "lean", "eval.json"),
            flow_doc(accepted=True, task="sc", variant="lean"),
        )
        lean = self.check("lean")
        self.assertEqual((lean["ok"], lean["required_gates"]), (True, []))
        timeout = flow_doc(
            task="sc",
            variant="lean",
            outcome="non_convergence",
            launch_rc=124,
            launch_status="launch-timeout",
            launch_completed=False,
        )
        timeout_hist = timeout["iteration_history"]
        timeout_hist[0]["outcome"] = "non_convergence"
        write_review(self.out, ("sc", "lean", "eval.json"), timeout)
        self.assertTrue(self.check("lean")["ok"])
        timeout_hist[-1].pop("launch_rc")
        write_review(self.out, ("sc", "lean", "eval.json"), timeout)
        self.assertFalse(self.check("lean")["ok"])
        write_review(self.out, full, flow_doc(task="sc", variant="full"))
        self.assertEqual((self.check()["ok"], self.check("missing-variant")["ok"]), (True, False))
        accepted = flow_doc(
            accepted=True,
            task="sc",
            variant="full",
            iters=1,
            stages=[stage("reviewer", 1, "approve")],
        )
        mutations = (
            lambda d: d["iteration_history"][-1].update(launch_completed=False),
            lambda d: d["iteration_history"][-1].update(
                launch_completed=False,
                launch_rc=124,
                launch_status="launch-timeout",
                outcome="non_convergence",
            ),
            lambda d: d.update(outcome=[]),
            lambda d: d.update(iters=True),
            lambda d: d.update(review_cycles=True),
            lambda d: d["stages"][0].update(attempt=True),
        )
        for mutate in mutations:
            record = json.loads(json.dumps(accepted))
            mutate(record)
            write_review(self.out, full, record)
            self.assertFalse(self.check()["ok"])
        self.config.write_text(json.dumps([]))
        self.assert_case(self.check(), "flow config")


if __name__ == "__main__":
    unittest.main()
