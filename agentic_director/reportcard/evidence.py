"""Validate one scheduled run before scoring any trial."""

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

Record = dict[str, object]
MAX_SIZE = 8 * 1024 * 1024
MAX_ROUNDS = 100
MAX_GATES = 100
MAX_TRIALS = 1000
MAX_TEXT = 256
MAX_COUNTER = 10**15
COUNTERS = {
    "input_tokens", "output_tokens", "reasoning_tokens", "review_tokens", "orchestration_tokens",
    "cache_read", "cache_write", "peak_tokens", "window", "compactions", "truncations",
    "evictions", "malformed_calls", "calls", "tool_turns", "human_messages", "off_script", "permission_prompts",
}
MEASURES = {"seconds", "wh", "human_wait_seconds", "ttft_seconds", "delivery_seconds",
            "review_seconds", "orchestration_seconds", "review_wh", "orchestration_wh"}
INTERVENTIONS = {"human_messages", "off_script", "permission_prompts"}


class Mode(StrEnum):
    """Keep independent checks separate from workflow approvals."""

    WORKFLOW = "workflow"
    ONE_SHOT = "one_shot"


class Stop(StrEnum):
    """Only explicit server overflow and verified window stops prove exhaustion."""

    APPROVED = "approved"
    PASSED = "passed"
    SERVER_OVERFLOW = "server_overflow"
    WINDOW_STOP = "window_stop"
    LENGTH = "length"
    OUTPUT_CAP = "output_cap"
    TIMEOUT = "timeout"
    BUDGET = "budget"
    REJECTED = "rejected"
    INFRASTRUCTURE = "infrastructure"
    ABORTED = "aborted"
    DISPUTED = "disputed"
    UNKNOWN = "unknown"
    INCOMPLETE = "incomplete"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Profile:
    """Hold the fixed lineup, checks and run identity."""

    run: str
    mode: Mode
    round_cap: int
    lineup: dict[str, str]
    signer: str
    gates: list[str]
    energy_scope: str
    metadata: Record
    schedule: list[str]


@dataclass(frozen=True)
class Dispatch:
    """Identify a distinct builder invocation."""

    id: str
    slot: str
    pass_number: int
    rejected_by: str | None


@dataclass(frozen=True)
class Trial:
    """Retain the evidence behind each decision and cost."""

    id: str
    stop: Stop
    dispatches: list[Dispatch] | None
    evidence: Record
    metrics: dict[str, float | None]
    assisted: bool
    reasoning_cutoff: bool | None = None
    recheck_passed: bool | None = None

    @property
    def success(self) -> bool:
        """Count only autonomous successes."""
        return self.stop in (Stop.APPROVED, Stop.PASSED) and not self.assisted

    @property
    def exhausted(self) -> bool:
        """Count only confirmed context stops."""
        return self.stop in (Stop.SERVER_OVERFLOW, Stop.WINDOW_STOP)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _unique(items: list[tuple[str, object]]) -> Record:
    result = dict(items)
    _require(len(result) == len(items), "duplicate JSON key")
    return result


def _record(value: object, required: set[str], optional: set[str] | None = None) -> Record:
    if not isinstance(value, dict) or not required <= value.keys() <= required | (optional or set()):
        msg = f"expected fields {sorted(required)} and no unknown fields"
        raise ValueError(msg)
    return value


def _label(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,95}", value):
        msg = "invalid identifier"
        raise ValueError(msg)
    return value


def _count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_COUNTER:
        msg = "expected a nonnegative integer"
        raise ValueError(msg)
    return value


def _items(value: object) -> list[object]:
    if isinstance(value, list):
        return value
    msg = "expected an array"
    raise ValueError(msg)


def _labels(value: object) -> list[str]:
    labels = [_label(item) for item in _items(value)]
    _require(bool(labels) and len(labels) == len(set(labels)), "expected distinct nonempty identifiers")
    return labels


def _metadata(value: object) -> Record:
    groups = _record(value, set(), {"hardware", "server", "models", "QualityBench", "BetterBench"})
    for group in groups.values():
        if not isinstance(group, dict) or not group:
            msg = "expected nonempty metadata fields"
            raise ValueError(msg)
        for key, field in group.items():
            _label(key)
            if isinstance(field, str):
                _require(field.isprintable() and len(field) <= MAX_TEXT, "invalid metadata text")
            elif field is not None:
                _measure(field)
    return groups


def _measure(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= MAX_COUNTER:
        msg = "expected a finite nonnegative measurement"
        raise ValueError(msg)
    return value


def _profile(raw: Record) -> Profile:
    _require(raw["mode"] in tuple(Mode), "invalid mode")
    mode = Mode(_label(raw["mode"]))
    cap = _count(raw["round_cap"])
    _require(0 < cap <= MAX_ROUNDS, "invalid round cap")
    _require(len(_items(raw["gates"])) <= MAX_GATES, "too many gates")
    slots = _record(raw["lineup"], set(), {"implementer", "bug-squasher"})
    _require(bool(slots), "empty lineup")
    if mode == Mode.ONE_SHOT:
        _require(cap == len(slots) == 1, "one shot requires one slot and one round")
    return Profile(_label(raw["run"]), mode, cap, {k: _label(v) for k, v in slots.items()},
                   _label(raw["signer"]), _labels(raw["gates"]), _label(raw["energy_scope"]),
                   _metadata(raw.get("metadata", {})), _labels(raw["schedule"]))


def _dispatches(value: object, profile: Profile, seen: set[str]) -> list[Dispatch] | None:
    if value is None:
        return None
    unique: dict[str, Dispatch] = {}
    for item in _items(value):
        row = _record(item, {"id", "slot", "pass"}, {"rejected_by"})
        rejection = _label(row["rejected_by"]) if "rejected_by" in row else None
        _require(rejection is None or rejection in profile.gates, "unexpected rejection stage")
        event = Dispatch(_label(row["id"]), _label(row["slot"]), _count(row["pass"]), rejection)
        _require(event.slot in profile.lineup and event.pass_number > 0, "unexpected slot or pass")
        _require(event.id not in seen and unique.setdefault(event.id, event) == event, "conflicting dispatch")
    _require(0 < len(unique) <= profile.round_cap, "invalid dispatch count")
    seen.update(unique)
    events = list(unique.values())
    passes = [event.pass_number for event in events]
    _require(passes == sorted(passes) and passes[-1] == len(set(passes)), "inconsistent pass numbers")
    return events


def _decision(row: Record, profile: Profile, stop: Stop, events: list[Dispatch] | None) -> Record:
    proof: Record = {key: row[key] for key in ("artifact", "checks", "approval") if key in row}
    if stop not in (Stop.APPROVED, Stop.PASSED):
        _require(not proof, "unexpected success evidence")
        return proof
    _require((stop == Stop.APPROVED) == (profile.mode == Mode.WORKFLOW), "wrong mode")
    if not events or events[-1].rejected_by:
        msg = "no eligible final dispatch"
        raise ValueError(msg)
    digest = _label(proof.get("artifact"))
    _require(bool(re.fullmatch("[0-9a-f]{64}", digest)), "expected SHA-256")
    _require(proof.get("checks") == dict.fromkeys(profile.gates, digest), "missing or stale checks")
    _require(proof.get("approval") == {"signer": profile.signer, "digest": digest, "dispatch": events[-1].id},
             "missing or stale sign-off")
    return proof


def _metrics(row: Record) -> dict[str, float | None]:
    metrics: dict[str, float | None] = {}
    for key in COUNTERS | MEASURES:
        value = row.get(key)
        if value is None and key not in INTERVENTIONS:
            metrics[key] = None
        else:
            metrics[key] = _count(value) if key in COUNTERS else _measure(value)
    _require(metrics["window"] != 0, "invalid context window")
    for low, high in (("reasoning_tokens", "output_tokens"), ("human_wait_seconds", "seconds"),
                      ("review_seconds", "seconds"), ("orchestration_seconds", "seconds"),
                      ("delivery_seconds", "seconds"), ("ttft_seconds", "seconds")):
        a, b = metrics[low], metrics[high]
        _require(a is None or b is None or a <= b, "inconsistent measurements")
    return metrics


def _trial(item: object, profile: Profile, seen: set[str]) -> Trial:
    optional = {"dispatches", "artifact", "checks", "approval", "reasoning_cutoff", "recheck_passed"}
    row = _record(item, {"id", "stop"}, COUNTERS | MEASURES | optional)
    _require(row["stop"] in tuple(Stop), "invalid stop")
    name, stop = _label(row["id"]), Stop(_label(row["stop"]))
    if stop == Stop.BLOCKED:
        _require(set(row) == {"id", "stop"}, "blocked trial has started evidence")
        return Trial(name, stop, None, {}, {}, False)
    events = _dispatches(row.get("dispatches"), profile, seen)
    proof = _decision(row, profile, stop, events)
    metrics = _metrics(row)
    if profile.mode == Mode.ONE_SHOT:
        _require(metrics["calls"] in (None, 1, 0), "multiple one-shot calls")
    if proof:
        _require(metrics["calls"] != 0, "success without calls")
    assisted = bool(metrics["human_messages"] or metrics["off_script"])
    cutoff, recheck = row.get("reasoning_cutoff"), row.get("recheck_passed")
    if cutoff is not None and not isinstance(cutoff, bool):
        msg = "invalid cutoff"
        raise ValueError(msg)
    if cutoff:
        _require(stop in (Stop.OUTPUT_CAP, Stop.BUDGET, Stop.WINDOW_STOP, Stop.SERVER_OVERFLOW)
                 and metrics["tool_turns"] == 0 and metrics["delivery_seconds"] is None
                 and bool(metrics["reasoning_tokens"]), "inconsistent reasoning cutoff")
    if recheck is not None and (not isinstance(recheck, bool) or not proof):
        msg = "invalid recheck"
        raise ValueError(msg)
    return Trial(name, stop, events, proof, metrics, assisted, cutoff, recheck)


def read_run(path: Path) -> tuple[Profile, list[Trial]]:
    """Read bounded JSON, rejecting duplicate, conflicting and unscheduled evidence."""
    with path.open("rb") as stream:
        data = stream.read(MAX_SIZE + 1)
    _require(len(data) <= MAX_SIZE, "run exceeds 8 MiB")
    raw = _record(json.loads(data.decode("utf-8"), object_pairs_hook=_unique),
                  {"version", "run", "mode", "round_cap", "lineup", "signer", "gates",
                   "energy_scope", "schedule", "trials"}, {"metadata"})
    _require(_count(raw["version"]) == 1, "unsupported version")
    profile = _profile(raw)
    _require(len(profile.schedule) <= MAX_TRIALS, "too many scheduled trials")
    _require(len(_items(raw["trials"])) <= len(profile.schedule), "too many trials")
    seen: set[str] = set()
    trials = [_trial(row, profile, seen) for row in _items(raw["trials"])]
    ids = {trial.id for trial in trials}
    _require(len(ids) == len(trials) and ids <= set(profile.schedule), "duplicate or unknown trial")
    return profile, trials
