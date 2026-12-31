"""Deterministic 0-100 component scoring for benchmark runs.

A score is a profile, never one blended number.  The functions here are pure
and take already-extracted facts so that parsing, isolation, and integration
can be tested separately from the formulas.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

SCHEMA_VERSION = 2
QUALITY_OUTCOMES = {"solved", "failed_checks", "non_convergence"}
INVALID_OUTCOMES = {"infrastructure_failure"}


def _percent(part: int, whole: int) -> float:
    if whole <= 0:
        return 0.0
    return round(100.0 * part / whole, 2)


def requirement_credit(value: object) -> float:
    """Return fractional credit in [0, 1] for one requirement result."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return max(0.0, min(1.0, float(value)))
    if isinstance(value, dict):
        credit = value.get("credit")
        if isinstance(credit, (int, float)):
            return max(0.0, min(1.0, float(credit)))
        total = value.get("total")
        passed = value.get("passed")
        if (
            isinstance(total, (int, float))
            and total > 0
            and isinstance(passed, (int, float))
        ):
            return max(0.0, min(1.0, float(passed) / float(total)))
    return 0.0


def requirement_acceptance(
    requirements: dict[str, Any] | None,
    *,
    integrity_ok: bool,
    outcome: str,
) -> float | None:
    """Score one iteration from frozen requirement progress or booleans.

    Each requirement has equal weight and fractional credit is averaged within
    each requirement.  Integrity violations score zero; non-convergence keeps
    partial functional progress but cannot satisfy the delivery gate.
    """
    if outcome in INVALID_OUTCOMES:
        return None
    if not integrity_ok or outcome == "integrity_violation":
        return 0.0
    if not requirements:
        return 0.0
    credit_values = [requirement_credit(value) for value in requirements.values()]
    return round(100.0 * sum(credit_values) / len(credit_values), 2)


def repair_efficiency(
    *,
    solved: bool,
    repair_cycles: int | None,
    max_iters: int | None,
) -> float | None:
    """Score repair-cycle efficiency for repair-enabled tasks.

    Single-pass tasks (``max_iters`` of one or less) are not applicable and
    return ``None``.  With N attempts, solving after r repair cycles scores
    ``100 * (1 - r/N)``; an unsolved task scores zero.
    """
    if max_iters is None or max_iters <= 1:
        return None
    if not solved:
        return 0.0
    cycles = max(0, int(repair_cycles or 0))
    return round(max(0.0, 100.0 * (1.0 - cycles / max_iters)), 2)


def review_efficiency(
    *,
    accepted: bool,
    review_cycles: int | None,
    max_review_cycles: int | None,
) -> float | None:
    """Score review-cycle efficiency for review-enabled flow tasks.

    ``max_review_cycles`` is the number of permitted review rounds, so the
    budget includes the initial accepted delivery as well as each review
    round: ``V = max_review_cycles + 1``.  Accepted with zero rounds is 100;
    accepted after the final permitted round still has a positive score.
    Tasks without review are not applicable and return ``None``.
    """
    if max_review_cycles is None or max_review_cycles <= 0:
        return None
    if not accepted:
        return 0.0
    cycles = max(0, int(review_cycles or 0))
    budget = int(max_review_cycles) + 1
    return round(max(0.0, 100.0 * (1.0 - cycles / budget)), 2)


def _build_iteration_record(
    item: dict[str, Any],
    cumulative_ms: int | None,
) -> tuple[dict[str, Any], float | None, int | None]:
    requirement_data = item.get("requirement_progress") or item.get("requirements")
    acceptance = requirement_acceptance(
        requirement_data,
        integrity_ok=bool(item.get("integrity_ok", True)),
        outcome=str(item.get("outcome", "failed_checks")),
    )
    elapsed_seen = item.get("elapsed_ms") is not None
    cumulative_seen = item.get("cumulative_elapsed_ms") is not None
    if cumulative_seen:
        cumulative_ms = int(item["cumulative_elapsed_ms"])
    elif elapsed_seen:
        cumulative_ms = (cumulative_ms or 0) + int(item["elapsed_ms"])
    iteration_cumulative_ms = (
        cumulative_ms if (cumulative_seen or elapsed_seen) else None
    )
    iteration_elapsed_ms = int(item["elapsed_ms"]) if elapsed_seen else None
    requirement_values = requirement_data or {}
    full_passed = sum(
        1
        for value in requirement_values.values()
        if requirement_credit(value) >= 1.0 - 1e-9
    )
    record = {
        "iter": int(item.get("iter", 0)),
        "acceptance": acceptance,
        "pass": bool(item.get("pass", False)),
        "outcome": item.get("outcome", "failed_checks"),
        "integrity_ok": bool(item.get("integrity_ok", True)),
        "requirements_passed": full_passed,
        "requirements_total": len(requirement_values),
        "requirement_progress": requirement_data,
        "tests_passed": item.get("tests_passed"),
        "tests_total": item.get("tests_total"),
        "tests_skipped": item.get("tests_skipped"),
        "expected_tests": item.get("expected_tests"),
        "elapsed_s": (
            round(iteration_elapsed_ms / 1000.0, 3)
            if iteration_elapsed_ms is not None
            else None
        ),
        "cumulative_elapsed_s": (
            round(iteration_cumulative_ms / 1000.0, 3)
            if iteration_cumulative_ms is not None
            else None
        ),
        "timing_valid": elapsed_seen or cumulative_seen,
        "is_final": False,
    }
    return record, acceptance, cumulative_ms


def summarize_run(
    iterations: list[dict[str, Any]],
    *,
    max_iters: int,
    task_kind: str = "coding",
    max_review_cycles: int | None = None,
    review_cycles: int | None = None,
    accepted: bool | None = None,
    elapsed_ms: int | None = None,
    telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a versioned component profile for one task run.

    Each iteration is expected to carry ``iter``, ``requirements`` (a mapping
    of frozen requirement id to bool), ``integrity_ok``, ``outcome``, and
    ``pass``.  Raw test counts are optional diagnostics.
    """
    ordered = sorted(iterations, key=lambda item: int(item.get("iter", 0)))
    profile: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "task_kind": task_kind,
        "max_iters": int(max_iters),
        "iterations": [],
        "valid": True,
        "incomplete": False,
        "outcome": "not_run",
        "delivered_acceptance": None,
        "best_partial_acceptance": None,
        "acceptance_at_1": None,
        "first_pass": False,
        "pass_at_1": False,
        "pass_at_n": False,
        "repair_cycles": 0,
        "repair_efficiency": None,
        "review_cycles": review_cycles,
        "review_efficiency": None,
        "delivery_time_s": (
            round(int(elapsed_ms) / 1000.0, 3) if elapsed_ms is not None else None
        ),
        "time_to_full_pass_s": None,
        "right_censored": False,
        "attempt_count": 0,
        "telemetry": dict(telemetry or {}),
    }
    if not ordered:
        profile["valid"] = False
        profile["incomplete"] = True
        return profile

    scores: list[float | None] = []
    cumulative_ms: int | None = None
    for item in ordered:
        record, acceptance, cumulative_ms = _build_iteration_record(item, cumulative_ms)
        scores.append(acceptance)
        profile["iterations"].append(record)
    if profile["iterations"]:
        profile["iterations"][-1]["is_final"] = True
        profile["attempt_count"] = len(profile["iterations"])
        final_cumulative = profile["iterations"][-1]["cumulative_elapsed_s"]
        if final_cumulative is not None:
            profile["delivery_time_s"] = final_cumulative

    final = ordered[-1]
    final_outcome = str(final.get("outcome", "failed_checks"))
    profile["outcome"] = final_outcome
    invalid = final_outcome in INVALID_OUTCOMES or any(
        str(item.get("outcome")) in INVALID_OUTCOMES for item in ordered
    )
    if invalid:
        profile["valid"] = False
        profile["incomplete"] = True
        return profile

    numeric = [score for score in scores if score is not None]
    if numeric:
        profile["acceptance_at_1"] = scores[0]
        profile["delivered_acceptance"] = scores[-1]
        profile["best_partial_acceptance"] = max(numeric)

    profile["pass_at_1"] = bool(ordered[0].get("pass", False))
    profile["first_pass"] = profile["pass_at_1"]
    profile["pass_at_n"] = any(bool(item.get("pass", False)) for item in ordered)
    first_solved_record = next(
        (record for record in profile["iterations"] if record.get("pass")),
        None,
    )
    if (
        first_solved_record is not None
        and first_solved_record.get("cumulative_elapsed_s") is not None
    ):
        profile["time_to_full_pass_s"] = first_solved_record["cumulative_elapsed_s"]
    profile["right_censored"] = not profile["pass_at_n"]

    first_solved = next(
        (
            int(item.get("iter", index + 1))
            for index, item in enumerate(ordered)
            if bool(item.get("pass", False))
        ),
        None,
    )
    if first_solved is not None:
        profile["repair_cycles"] = max(0, first_solved - 1)
    else:
        profile["repair_cycles"] = max(0, len(ordered) - 1)
    profile["repair_efficiency"] = repair_efficiency(
        solved=profile["pass_at_n"],
        repair_cycles=profile["repair_cycles"],
        max_iters=max_iters,
    )
    if max_review_cycles is not None:
        profile["review_efficiency"] = review_efficiency(
            accepted=bool(accepted) if accepted is not None else profile["pass_at_n"],
            review_cycles=review_cycles,
            max_review_cycles=max_review_cycles,
        )
    return profile


def profile_from_checks(
    checks: dict[str, bool] | None,
    *,
    task_kind: str,
    max_iters: int = 1,
    elapsed_ms: int | None = None,
    telemetry: dict[str, Any] | None = None,
    solved: bool | None = None,
    outcome: str | None = None,
) -> dict[str, Any]:
    """Build a single-iteration profile for a checks-based task."""
    requirements = {str(key): bool(value) for key, value in (checks or {}).items()}
    solved_value = (
        bool(solved)
        if solved is not None
        else bool(requirements) and all(requirements.values())
    )
    eff_outcome = outcome if outcome is not None else ("solved" if solved_value else "failed_checks")
    iteration = {
        "iter": 1,
        "requirements": requirements,
        "integrity_ok": True,
        "outcome": eff_outcome,
        "pass": bool(solved_value and eff_outcome == "solved"),
    }
    if elapsed_ms is not None:
        iteration["elapsed_ms"] = int(elapsed_ms)
        iteration["cumulative_elapsed_ms"] = int(elapsed_ms)
    return summarize_run(
        [iteration],
        max_iters=max_iters,
        task_kind=task_kind,
        elapsed_ms=elapsed_ms,
        telemetry=telemetry,
    )


def add_profile_fields(
    record: dict[str, Any], profile: dict[str, Any],
) -> dict[str, Any]:
    """Attach a component profile and its top-level aliases to a record."""
    record["score_profile"] = profile
    for key in (
        "delivered_acceptance",
        "best_partial_acceptance",
        "acceptance_at_1",
        "repair_efficiency",
        "review_efficiency",
        "valid",
        "incomplete",
    ):
        record[key] = profile.get(key)
    return record


def aggregate_profiles(
    profiles: Iterable[dict[str, Any]],
    *,
    planned_tasks: int | None = None,
) -> dict[str, Any]:
    """Aggregate task profiles with equal task weight and explicit coverage."""
    all_profiles = list(profiles)
    valid = [
        profile
        for profile in all_profiles
        if profile.get("valid") and profile.get("delivered_acceptance") is not None
    ]
    invalid = [profile for profile in all_profiles if profile not in valid]

    def mean_field(name: str) -> float | None:
        values = [
            float(profile[name]) for profile in valid if profile.get(name) is not None
        ]
        if not values:
            return None
        return round(sum(values) / len(values), 2)

    planned = (
        int(planned_tasks) if planned_tasks is not None else max(1, len(all_profiles))
    )
    coverage = round(len(valid) / planned, 4) if planned > 0 else 0.0
    full_pass_times = sorted(
        float(profile["time_to_full_pass_s"])
        for profile in valid
        if profile.get("time_to_full_pass_s") is not None
    )
    median_full_pass = (
        round(
            (
                full_pass_times[len(full_pass_times) // 2]
                if len(full_pass_times) % 2
                else (
                    full_pass_times[len(full_pass_times) // 2 - 1]
                    + full_pass_times[len(full_pass_times) // 2]
                )
                / 2
            ),
            3,
        )
        if full_pass_times
        else None
    )
    delivered_mean = mean_field("delivered_acceptance")
    pass_rate = (
        round(100.0 * sum(1 for p in valid if p.get("pass_at_n")) / len(valid), 2)
        if valid
        else None
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "planned_tasks": planned,
        "observed_tasks": len(all_profiles),
        "valid_tasks": len(valid),
        "invalid_tasks": len(invalid),
        "missing_tasks": max(0, planned - len(all_profiles)),
        "coverage": coverage,
        "incomplete": bool(invalid) or len(valid) < planned,
        "overall_score": delivered_mean,
        "delivered_acceptance": delivered_mean,
        "best_partial_acceptance": mean_field("best_partial_acceptance"),
        "acceptance_at_1": mean_field("acceptance_at_1"),
        "first_pass_rate": round(
            100.0 * sum(1 for p in valid if p.get("pass_at_1")) / len(valid), 2,
        )
        if valid
        else None,
        "pass_at_n_rate": pass_rate,
        "strict_pass_rate": pass_rate,
        "solved_tasks": len(full_pass_times),
        "median_time_to_full_pass_s": median_full_pass,
        "repair_efficiency": mean_field("repair_efficiency"),
        "review_efficiency": mean_field("review_efficiency"),
        "delivery_time_s_total": round(
            sum(float(p.get("delivery_time_s") or 0.0) for p in valid), 3,
        ),
    }
