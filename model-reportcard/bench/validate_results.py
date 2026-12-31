"""Fail-closed result coverage/schema validation for completed suite commands."""

from __future__ import annotations

import json
from pathlib import Path

try:
    from .suites import scoring
except ImportError:
    from suites import scoring

REPO_ROOT = Path(__file__).resolve().parents[2]
QUALITY_SUITES = {"real_issues", "spec", "polyglot", "pm_meeting"}
AGENTPERF_PLANNED_TURNS = 168
AGENTPERF_PLANNED_TASKS = 8
_MAX_PERCENT = 100
VALID_PROFILE_OUTCOMES = {
    "solved",
    "failed_checks",
    "non_convergence",
    "integrity_violation",
}


def _arg(argv: list[str], name: str) -> str | None:
    if name not in argv:
        return None
    index = argv.index(name)
    if index + 1 >= len(argv):
        return None
    return argv[index + 1]


def _resolve_out(argv: list[str]) -> Path | None:
    raw = _arg(argv, "--out")
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path.resolve()


def _task_names(suite: str, argv: list[str]) -> list[str]:
    raw = _arg(argv, "--exercises") if suite == "polyglot" else _arg(argv, "--tasks")
    if raw is None:
        raw = _arg(argv, "--task")
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def stage_names(stages: object) -> list[str]:
    """Return ordered gated stage names from a parsed review_stages value."""
    if not isinstance(stages, list) or any(
        not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"]
        for s in stages
    ):
        msg = "invalid review_stages for flow variant"
        raise ValueError(msg)
    return [s["name"] for s in stages if s["name"] != "documenter"]


def _positive_int(value: object) -> bool:
    return type(value) is int and value >= 1


def _finite_percent(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= _MAX_PERCENT
    )


def _launch_ok(attempt: object, *, approval: bool = False, flow: bool = False) -> bool:
    if not isinstance(attempt, dict):
        return False
    rc, status, done = (attempt.get(key) for key in ("launch_rc", "launch_status", "launch_completed"))
    if type(rc) is not int or (approval and done is not True):
        return False
    if flow and not isinstance(done, bool):
        return False
    complete = isinstance(status, str) and status == "completed" and rc == 0
    timeout = (
        isinstance(status, str)
        and status in {"launch-timeout", "turn-limit"}
        and rc != 0
        and done is False
        and attempt.get("outcome") == "non_convergence"
    )
    return (complete and (not flow or done is True)) or timeout


def _record_errors(
    label: str,
    doc: object,
    *,
    kind: str | None = None,
    variant: str | None = None,
) -> list[str]:
    if not isinstance(doc, dict):
        return [f"{label}: eval.json is not an object"]
    get, profile = doc.get, doc.get("score_profile")
    if not isinstance(profile, dict):
        return [f"{label}: missing score_profile"]
    pget = profile.get
    outcome, actual = get("outcome"), pget("outcome")
    effective = outcome if isinstance(outcome, str) else actual if isinstance(actual, str) else None
    wrong_false = get("pass") is False or get("accepted") is False
    wrong_true = get("pass") is True or get("accepted") is True
    bad_outcomes = {"failed_checks", "non_convergence", "integrity_violation"}
    checks = (
        (get("valid") is not True, f"top-level valid={get('valid')!r}"), (get("incomplete") is True, "incomplete=true"),
        (bool(get("infrastructure_failures")), "infrastructure failures present"),
        (pget("schema_version") != scoring.SCHEMA_VERSION, "schema_version mismatch"),
        (pget("valid") is not True, f"invalid profile valid={pget('valid')!r}"), (pget("incomplete") is True, "profile incomplete=true"),
        (str(actual or "") not in VALID_PROFILE_OUTCOMES, f"invalid outcome {actual!r}"),
        (outcome is not None and str(outcome) not in VALID_PROFILE_OUTCOMES, f"invalid top-level outcome {outcome!r}"),
        (outcome is not None and actual != outcome, f"profile outcome {actual!r} != {outcome!r}"),
        (effective == "solved" and wrong_false, "solved contradicts pass/accepted=false"),
        (effective in bad_outcomes and wrong_true, f"{effective} contradicts pass/accepted=true"),
        (pget("valid") is True and pget("delivered_acceptance") is None, "valid profile has null delivered_acceptance"))
    errors = [f"{label}: {message}" for bad, message in checks if bad]
    errors.extend(f"{label}: {key}={pget(key)!r} is not a finite percent"
                  for key in ("delivered_acceptance", "best_partial_acceptance", "acceptance_at_1")
                  if pget(key) is not None and not _finite_percent(pget(key)))
    for key, expected in (("task_kind", kind), ("variant", variant)):
        value = pget(key) if key == "task_kind" else get(key)
        if expected is not None and value != expected:
            errors.append(f"{label}: {key}={value!r} != {expected!r}")
    if kind in {"role_chain", "approval"}:
        history = get("iteration_history")
        evidence = history if isinstance(history, list) and history else []
        if history is not None and not evidence:
            errors.append(f"{label}: malformed launch history")
        errors.extend(
            f"{label}: launch did not complete successfully"
            for attempt in [doc, *evidence]
            if not _launch_ok(attempt, approval=kind == "approval")
        )
    return errors


def flow_gates(config_path: Path, scenario: str, variant: str) -> list[str]:
    """Return the ordered gated review stage names for one flow variant."""
    config: object = json.loads(config_path.read_text(encoding="utf-8"))
    record: object = config.get("scenarios") if isinstance(config, dict) else None
    for key in (scenario, "variants", variant):
        record = record.get(key) if isinstance(record, dict) else None
    if not isinstance(record, dict):
        msg = f"unknown flow {scenario!r}/{variant!r}"
        raise TypeError(msg)
    return stage_names(record.get("review_stages"))


def _review_proof_errors(
    doc: dict[str, object],
    gates: list[str],
    final: int,
    review_cycles: object,
) -> list[str]:
    if not _positive_int(review_cycles):
        return ["review_cycles is not a positive integer"]
    stages = doc.get("stages")
    if not isinstance(stages, list) or any(not isinstance(s, dict) for s in stages):
        return ["accepted flow has malformed review stages"]
    proof = [s for s in stages if s.get("name") in gates and type(s.get("attempt")) is int and s.get("attempt") == final]
    errors: list[str] = []
    if [str(s.get("name")) for s in proof] != gates:
        errors.append(f"decision proof {[s.get('name') for s in proof]!r} != {gates!r}")
    if not all(_positive_int(s.get("round")) and s.get("round") == review_cycles and s.get("phase") == "review"
               and type(s.get("launch_rc")) is int and s.get("launch_rc") == 0 and s.get("status") == "completed"
               and s.get("stop_reason") == "stop" and s.get("terminal_reason") == "stop"
               and s.get("decision") == "approve" for s in proof):
        errors.append("decision proof is stale or not approved")
    return errors


def flow_eval_errors(
    doc: object,
    *,
    scenario: str,
    variant: str,
    gates: list[str],
) -> list[str]:
    """Return errors for one flow record against the requested review gates."""
    errors = _record_errors(scenario, doc, kind="flow", variant=variant)
    if not isinstance(doc, dict):
        return errors
    if doc.get("task") != scenario:
        errors.append(f"record task {doc.get('task')!r} mismatch")
    accepted, history = doc.get("accepted"), doc.get("iteration_history")
    if not isinstance(accepted, bool) or not isinstance(history, list) or not history:
        return [*errors, "flow has no launch history"]
    if any(not _launch_ok(item, flow=True) for item in history):
        errors.append("flow attempt launch evidence is incomplete")
    final = history[-1]
    number = final.get("iter") if isinstance(final, dict) else None
    if accepted and not _launch_ok(final, flow=True, approval=True):
        errors.append("accepted flow final launch is not completed")
    if (not _positive_int(number) or number != len(history)
            or not _positive_int(doc.get("iters")) or doc.get("iters") != len(history)
            or (accepted and final.get("attempt_accepted") is not True)):
        return [*errors, "malformed final flow attempt"]
    if accepted and gates:
        errors.extend(_review_proof_errors(doc, gates, number, doc.get("review_cycles")))
    return errors


def _flow_response(out: Path | None, errors: list[str], **extra: object) -> dict[str, object]:
    return {"ok": not errors, "suite": "flow", "errors": errors, **extra} | (
        {"out": str(out)} if out is not None else {})


def validate_flow(argv: list[str]) -> dict[str, object]:
    """Validate the flow eval.json at ``<out>/<scenario>/<variant>``."""
    out, scenario, variant, raw = (_resolve_out(argv), *(_arg(argv, key) for key in ("--scenario", "--variant", "--config")))
    if out is None or not scenario or not variant or not raw:
        missing = "--out" if out is None else "--scenario or --variant" if not scenario or not variant else "--config"
        return _flow_response(out, [f"missing {missing}"])
    path = Path(raw)
    try:
        gates = flow_gates(path if path.is_absolute() else REPO_ROOT / path, scenario, variant)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return _flow_response(out, [f"invalid flow config: {exc}"])
    cache = (out / scenario / variant / "eval.json").resolve()
    if not cache.is_file():
        return _flow_response(out, [f"missing {cache}"])
    try:
        doc = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _flow_response(out, [f"malformed eval.json ({exc.__class__.__name__})"])
    errors = flow_eval_errors(doc, scenario=scenario, variant=variant, gates=gates)
    return _flow_response(out, errors, path=str(cache), required_gates=gates)


def _agentperf_doc_errors(doc: object) -> list[str]:
    if not isinstance(doc, dict):
        return ["AgentPerf output is not an object"]
    errors: list[str] = []
    if doc.get("valid") is not True:
        errors.append(f"AgentPerf valid={doc.get('valid')!r}")
    if int(doc.get("turns_total") or 0) != AGENTPERF_PLANNED_TURNS:
        errors.append(
            f"AgentPerf turns_total={doc.get('turns_total')} != "
            f"{AGENTPERF_PLANNED_TURNS}",
        )
    if int(doc.get("turns_ok") or 0) != AGENTPERF_PLANNED_TURNS:
        errors.append(
            f"AgentPerf turns_ok={doc.get('turns_ok')} != {AGENTPERF_PLANNED_TURNS}",
        )
    tasks = doc.get("tasks")
    if not isinstance(tasks, list) or len(tasks) != AGENTPERF_PLANNED_TASKS:
        errors.append(
            f"AgentPerf tasks count={len(tasks) if isinstance(tasks, list) else None} "
            f"!= {AGENTPERF_PLANNED_TASKS}",
        )
    return errors


def validate_agentperf(argv: list[str]) -> dict[str, object]:
    out = _resolve_out(argv)
    errors: list[str] = []
    if out is None:
        return {"ok": False, "suite": "agentperf", "errors": ["missing --out"]}
    raw_c = _arg(argv, "--concurrency") or "1"
    try:
        concurrency = int(raw_c)
    except ValueError:
        return {
            "ok": False,
            "suite": "agentperf",
            "errors": [f"invalid concurrency {raw_c!r}"],
        }
    path = out / f"agentperf-c{concurrency}.json"
    invalid_files = sorted(
        str(p.name) for p in out.glob(f"agentperf-c{concurrency}.invalid-*.json")
    )
    if invalid_files:
        errors.append("invalid AgentPerf output present: " + ", ".join(invalid_files))
    if not path.is_file():
        errors.append(f"missing {path}")
        return {"ok": False, "suite": "agentperf", "out": str(out), "errors": errors}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"malformed {path.name}: {exc.__class__.__name__}")
        return {"ok": False, "suite": "agentperf", "out": str(out), "errors": errors}
    errors.extend(_agentperf_doc_errors(doc))
    return {
        "ok": not errors,
        "suite": "agentperf",
        "out": str(out),
        "path": str(path),
        "errors": errors,
    }


def _profile_errors(
    task: str,
    doc: dict[str, object],
    profile: dict[str, object],
) -> list[str]:
    errors: list[str] = []
    if profile.get("schema_version") != scoring.SCHEMA_VERSION:
        errors.append(
            f"{task}: score_profile schema_version="
            f"{profile.get('schema_version')!r} != {scoring.SCHEMA_VERSION}",
        )
    if profile.get("valid") is not True:
        errors.append(
            f"{task}: infrastructure-invalid or incomplete profile "
            f"(valid={profile.get('valid')!r}, "
            f"outcome={profile.get('outcome')!r})",
        )
    if profile.get("incomplete") is True:
        errors.append(f"{task}: profile incomplete=true")
    outcome = str(profile.get("outcome") or doc.get("outcome") or "")
    if outcome not in VALID_PROFILE_OUTCOMES:
        errors.append(f"{task}: invalid outcome {outcome!r}")
    if profile.get("delivered_acceptance") is None and profile.get("valid"):
        errors.append(f"{task}: valid profile has null delivered_acceptance")
    return errors


def _task_eval_errors(task: str, path: Path, suite: str, *, reviewed: bool) -> list[str]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{task}: malformed eval.json ({exc.__class__.__name__})"]
    if not isinstance(doc, dict):
        return [f"{task}: eval.json is not an object"]
    errors: list[str] = []
    if reviewed:
        errors.extend(_record_errors(task, doc, kind=suite))
    if doc.get("task") != task:
        errors.append(f"{task}: record task field {doc.get('task')!r} mismatch")
    if reviewed:
        return errors
    profile = doc.get("score_profile")
    if not isinstance(profile, dict):
        return [*errors, f"{task}: missing score_profile"]
    return [*errors, *_profile_errors(task, doc, profile)]


def validate_command_results(suite: str, argv: list[str]) -> dict[str, object]:
    """Validate a completed command's output files and schema."""
    if suite == "agentperf":
        return validate_agentperf(argv)
    if suite == "flow":
        return validate_flow(argv)
    reviewed = suite in {"role_chain", "approval"}
    if suite not in QUALITY_SUITES and not reviewed:
        return {"ok": True, "suite": suite, "skipped": True, "errors": []}
    out = _resolve_out(argv)
    errors: list[str] = []
    if out is None:
        return {"ok": False, "suite": suite, "errors": ["missing --out"]}
    tasks = _task_names(suite, argv)
    if not tasks:
        return {
            "ok": False,
            "suite": suite,
            "out": str(out),
            "errors": ["no selected task ids in command"],
        }
    expected = {task: out / task / "eval.json" for task in tasks}
    actual = (
        {path.resolve() for path in out.rglob("eval.json") if path.is_file()}
        if out.exists()
        else set()
    )
    expected_paths = {path.resolve() for path in expected.values()}
    missing = sorted(str(path) for path in expected_paths - actual)
    extra = sorted(str(path) for path in actual - expected_paths)
    if missing:
        errors.append("missing eval.json: " + ", ".join(missing))
    if extra:
        errors.append("unexpected/duplicate eval.json: " + ", ".join(extra))
    for task, path in sorted(expected.items()):
        if path.is_file():
            errors.extend(_task_eval_errors(task, path, suite, reviewed=reviewed))
    return {
        "ok": not errors,
        "suite": suite,
        "out": str(out),
        "expected_tasks": tasks,
        "observed_count": len(actual),
        "errors": errors,
    }
