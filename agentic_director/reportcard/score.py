"""Account for every started trial, including unsuccessful attempts."""

from collections import Counter
from dataclasses import dataclass
from statistics import median

from .evidence import Mode, Profile, Stop, Trial


@dataclass(frozen=True)
class Cost:
    """Withhold ratios if the numerator or denominator is unknown."""

    known: float
    coverage: int
    per_success: float | None
    reason: str | None
    unsuccessful_share: float | None
    exhausted_share: float | None


@dataclass(frozen=True)
class Observation:
    """Keep the original verdict alongside derived trial diagnostics."""

    trial: Trial
    rounds: int | None
    rounds_to_success: int | None
    by_slot: dict[str, int]
    rejections: dict[str, int]
    passes: int | None
    tokens: float | None
    peak_fraction: float | None
    reasoning_share: float | None
    pressure: bool | None
    excluding_human_wait: float | None


@dataclass(frozen=True)
class Result:
    """Expose the same figures to all output formats."""

    version: int
    profile: Profile
    trials: list[Observation]
    counts: dict[str, int]
    incomplete: bool
    costs: dict[str, Cost]
    successes_by_round: list[int]
    median_rounds: float | None
    round_range: tuple[int, int] | None
    missing_reason: str = "Missing observations were not reported. Zero denominators give undefined ratios."


def _observe(trial: Trial) -> Observation:
    events = trial.dispatches or []
    rounds = len(events) or None
    metrics = trial.metrics
    prompt, output, reasoning = (metrics.get(k) for k in ("input_tokens", "output_tokens", "reasoning_tokens"))
    peak, window = metrics.get("peak_tokens"), metrics.get("window")
    seconds, wait = metrics.get("seconds"), metrics.get("human_wait_seconds")
    stress = [metrics.get(k) for k in ("compactions", "truncations", "evictions")]
    return Observation(
        trial, rounds, rounds if trial.success else None,
        dict(Counter(event.slot for event in events)),
        dict(Counter(event.rejected_by for event in events if event.rejected_by)),
        len({event.pass_number for event in events}) or None,
        prompt + output if prompt is not None and output is not None else None,
        peak / window if peak is not None and window else None,
        reasoning / output if reasoning is not None and output else None,
        True if any(stress) else None if None in stress else False,
        seconds - wait if seconds is not None and wait is not None else None,
    )


def _cost(started: list[Observation], values: list[float | None], successes: int) -> Cost:
    known = [(row.trial, value) for row, value in zip(started, values, strict=True) if value is not None]
    total = sum(value for _, value in known)
    reason = None
    if len(known) < len(started):
        reason = "missing measurements"
    elif not successes:
        reason = "no autonomous successes"
    complete = total and len(known) == len(started)
    return Cost(total, len(known), total / successes if not reason else None, reason,
                sum(v for t, v in known if not t.success) / total if complete else None,
                sum(v for t, v in known if t.exhausted) / total if complete else None)


def score(profile: Profile, trials: list[Trial]) -> Result:
    """Use all started trials for costs and count autonomous approvals cumulatively."""
    observations = [_observe(trial) for trial in trials]
    started = [row for row in observations if row.trial.stop != Stop.BLOCKED]
    rounds = [row.rounds_to_success for row in started if row.rounds_to_success is not None]
    successes = len(rounds)
    stops = Counter(t.stop for t in trials)
    pending = len(profile.schedule) - len(trials)
    counts = {
        "scheduled": len(profile.schedule), "started": len(started), "pending": pending,
        "blocked": stops[Stop.BLOCKED], "infrastructure": stops[Stop.INFRASTRUCTURE],
        "completed": len(started) - stops[Stop.INCOMPLETE] - stops[Stop.INFRASTRUCTURE] - stops[Stop.ABORTED],
        "autonomous": successes, "without_success": len(started) - successes,
        "assisted_success": stops[Stop.APPROVED] + stops[Stop.PASSED] - successes,
        "exhausted": sum(t.exhausted for t in trials), "ambiguous": stops[Stop.UNKNOWN] + stops[Stop.LENGTH],
        "reasoning_runaway": sum(bool(t.reasoning_cutoff) for t in trials),
        "rechecked": sum(t.recheck_passed is not None for t in trials),
        "failed_recheck": sum(t.recheck_passed is False for t in trials),
        "pressure": sum(bool(r.pressure) for r in started),
        "pressure_coverage": sum(r.pressure is not None for r in started),
    }
    costs = {key: _cost(started, [r.trial.metrics[key] for r in started], successes)
             for key in ("seconds", "wh", "review_tokens", "review_seconds", "review_wh",
                         "orchestration_tokens", "orchestration_seconds", "orchestration_wh")}
    costs["tokens"] = _cost(started, [r.tokens for r in started], successes)
    curve = []
    if profile.mode == Mode.WORKFLOW:
        costs["rounds"] = _cost(started, [r.rounds for r in started], successes)
        curve = [sum(n <= k for n in rounds) for k in range(1, profile.round_cap + 1)]
    return Result(1, profile, observations, counts, counts["completed"] != counts["scheduled"], costs, curve,
                  median(rounds) if rounds and curve else None, (min(rounds), max(rounds)) if rounds and curve else None)
