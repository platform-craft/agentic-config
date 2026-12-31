"""Compose role stages around a deterministic historical-issue task.

A lean variant runs only the implementer repair loop.  A full variant adds an
architect brief and blocking review gates.  Hidden tests remain the functional
oracle, while required approvals gate final delivery.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

try:
    from . import real_issues, role_chain, scoring
except ImportError:
    import real_issues
    import role_chain
    import scoring

_BENCH_DIR = str(Path(__file__).resolve().parents[1])
if _BENCH_DIR not in sys.path:
    sys.path.insert(0, _BENCH_DIR)
validate_results = importlib.import_module("validate_results")

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCH_SCRIPT = REPO_ROOT / "model-reportcard" / "harness" / "pi" / "launch.py"
DEFAULT_TIMEOUT_S = 1200

ReviewDecision = Literal["approve", "return", "unclear"]
VERDICT_CONTRACT = ("\n\n## Decision contract\nUse fence-free plain text. Feedback before the decision is allowed. "
                    "End with exactly one final line: `VERDICT: APPROVE` or `VERDICT: RETURN <reason>`; "
                    "write no other verdict line.\n")


def parse_review_decision(text: str) -> ReviewDecision:
    """Return the sole terminal verdict in fence-free plain text."""
    lines = [line for line in text.splitlines() if line.strip()]
    if any(line.lstrip().startswith(("```", "~~~")) for line in text.splitlines()):
        return "unclear"
    votes = [line for line in lines if "VERDICT:" in line]
    if not lines or len(votes) != 1 or votes[0] != lines[-1]:
        return "unclear"
    if re.fullmatch(r"VERDICT:[ \t]*APPROVE[ \t]*", lines[-1]):
        return "approve"
    if re.fullmatch(r"VERDICT:[ \t]*RETURN[ \t]+\S.*", lines[-1]):
        return "return"
    return "unclear"


def brief_reason(text: str) -> str:
    """Return the bounded reason tail used in repair feedback."""
    return text[-160:]


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_flow_config(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    base = path.resolve().parent
    for name, scenario in doc.get("scenarios", {}).items():
        scenario["name"] = name
        for key in ("real_config", "role_config"):
            if scenario.get(key):
                p = Path(scenario[key])
                scenario["_" + key] = str(
                    p if p.is_absolute() else (base / p).resolve(),
                )
    return doc


def launch_stage(
    name: str,
    model: str,
    base_url: str,
    api_key_file: str | None,
    prompt: str,
    tools: str,
    ws: Path,
    out: Path,
    timeout: int,
    max_turns: int = 0,
) -> tuple[int, str, dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    prompt_file = out.parent / f"prompt-{name}.md"
    prompt_file.write_text(
        f"# {name}\n\nDimension: agentic-flow\n## Candidate\n\n{prompt}\n\n"
        "## Grading\n\n1. Auto.\n2. Auto.\n3. Auto.\n4. Auto.\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    pi_dir = real_issues.pi_bin_dir()
    if pi_dir:
        env["PATH"] = f"{pi_dir}:{env.get('PATH', '')}"
    if api_key_file:
        env["PI_API_KEY"] = Path(api_key_file).read_text(encoding="utf-8").strip()
    argv = [
        sys.executable,
        str(LAUNCH_SCRIPT),
        "--task",
        str(prompt_file),
        "--out",
        str(out),
        "--base-url",
        base_url,
        "--model",
        model,
        "--tools",
        tools,
        "--workspace",
        str(ws),
        "--max-turns",
        str(max_turns),
        "--timeout",
        str(timeout),
        "--max-tokens",
        "32768",
    ]
    rc = subprocess.run(
        argv, cwd=REPO_ROOT, env=env, stdin=subprocess.DEVNULL, check=False,
    ).returncode
    md_path = out / "metadata.json"
    md = json.loads(md_path.read_text(encoding="utf-8")) if md_path.exists() else {}
    text = role_chain.extract_final_text(out / "evidence.jsonl")
    return rc, text, md


def role_prompt(role_config: dict[str, Any], task_name: str) -> str:
    if task_name not in role_config:
        msg = f"unknown role task: {task_name}"
        raise ValueError(msg)
    return str(role_config[task_name]["prompt"])


def stage_target(
    stage: dict[str, Any], args: argparse.Namespace,
) -> tuple[str, str, str | None]:
    if stage.get("slot") == "cloud":
        if not args.cloud_model or not args.cloud_base_url:
            msg = "cloud stage requires --cloud-model and --cloud-base-url"
            raise ValueError(msg)
        key = args.cloud_api_key_file or args.api_key_file
        return args.cloud_model, args.cloud_base_url, str(key) if key else None
    return (
        args.model,
        args.base_url,
        str(args.api_key_file) if args.api_key_file else None,
    )


def format_prompt(template: str, values: dict[str, str]) -> str:
    result = template
    for key, value in values.items():
        result = result.replace("{" + key + "}", value)
    return result


def diff_text(ws: Path, base_sha: str, limit: int = 12000) -> str:
    result = subprocess.run(
        ["git", "-C", str(ws), "diff", base_sha],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.stdout[-limit:]


def evaluation_failure(rec: dict[str, Any]) -> str | None:
    """Return the stop outcome for unusable evaluation evidence."""
    if not rec.get("integrity_ok", True):
        return "integrity_violation"
    if rec.get("evaluation_invalid"):
        return "infrastructure_failure"
    return None


def stage_record(
    name: str,
    role: str,
    phase: str,
    slot: str,
    model: str,
    rc: int,
    md: dict[str, Any],
    text: str,
) -> dict[str, Any]:
    return {
        "stage": name,
        "role": role,
        "phase": phase,
        "slot": slot,
        "model": model,
        "launch_rc": rc,
        "status": md.get("status", "missing-metadata" if not md else "unknown"),
        "stop_reason": md.get("stop_reason"),
        "elapsed_ms": int(md.get("elapsed_ms") or 0),
        "turns": int(md.get("turns") or 0),
        "input_tokens": int(md.get("input_tokens") or 0),
        "output_tokens": int(md.get("output_tokens") or 0),
        "total_tokens": int(md.get("total_tokens") or 0),
        "cost_usd": float(md.get("cost_usd") or 0.0),
        "text_chars": len(text),
    }


def _load_cached_flow(
    cache: Path,
    scenario_name: str,
    variant_name: str,
    gates: list[str],
) -> dict[str, Any] | None:
    if not cache.exists():
        return None
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        errors = validate_results.flow_eval_errors(
            cached, scenario=scenario_name, variant=variant_name, gates=gates,
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        errors = ["unreadable flow cache"]
    if errors:
        msg = f"invalid flow cache: {'; '.join(errors)}"
        raise ValueError(msg)
    return cached


def _run_brief_stage(
    brief_stage: dict[str, Any],
    role_tasks: dict[str, Any],
    args: argparse.Namespace,
    *,
    ws: Path,
    run_out: Path,
    timeout: int,
    artifacts: dict[str, str],
    stage_history: list[dict[str, Any]],
    infra_failures: list[dict[str, Any]],
) -> bool:
    if args.dry_run:
        stage_history.append(
            {
                "stage": brief_stage.get("name", "architect"),
                "phase": "brief",
                "dry_run": True,
            },
        )
        return True
    prompt = (
        role_prompt(role_tasks, brief_stage["role_task"])
        if brief_stage.get("role_task")
        else brief_stage["prompt"]
    )
    b_model, b_url, b_key = stage_target(brief_stage, args)
    slot = str(brief_stage.get("slot", "local"))
    stage_dir = run_out / "stages" / "brief"
    rc, text, md = launch_stage(
        brief_stage.get("name", "brief"),
        b_model,
        b_url,
        b_key,
        prompt,
        brief_stage.get("tools", "read,grep,find,ls"),
        ws,
        stage_dir,
        timeout,
        int(brief_stage.get("max_turns", 0)),
    )
    artifacts["brief"] = text
    record = stage_record(
        brief_stage.get("name", "brief"),
        "architect",
        "brief",
        slot,
        b_model,
        rc,
        md,
        text,
    )
    stage_history.append(record)
    if rc != 0 or record["status"] != "completed":
        infra_failures.append(
            {
                "stage": str(brief_stage.get("name", "brief")),
                "phase": "brief",
                "launch_rc": rc,
                "status": record["status"],
            },
        )
        return False
    return True


def _run_implementer_step(
    task: dict[str, Any],
    args: argparse.Namespace,
    *,
    iteration: int,
    max_iters: int,
    ws: Path,
    base_sha: str,
    run_out: Path,
    timeout: int,
    artifacts: dict[str, str],
    feedback: str,
    implementer_history: list[dict[str, Any]],
    infra_failures: list[dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    prompt = task["prompt"]
    if artifacts.get("brief"):
        prompt += "\n\n## Architect Brief\n" + artifacts["brief"]
    if feedback:
        prompt += (
            f"\n\n## Repair Iteration {iteration}/{max_iters}\n"
            "Fix the root cause of the failed checks. Do not weaken tests or add "
            "workarounds. Previous failure feedback:\n\n"
            f"```\n{feedback[-4000:]}\n```\n"
        )
    impl_dir = run_out / "stages" / f"implementer-{iteration}"
    rc, _text, md = launch_stage(
        f"implementer-{iteration}",
        args.model,
        args.base_url,
        str(args.api_key_file) if args.api_key_file else None,
        prompt,
        task.get("tools", "read,write,edit,bash"),
        ws,
        impl_dir,
        timeout,
        int(task.get("max_turns", 0)),
    )
    rec = real_issues.evaluate(task, ws, base_sha, impl_dir)
    launch_status = md.get("status")
    launch_ok = real_issues.launch_completed(rc, launch_status, md.get("stop_reason"))
    stop_outcome = evaluation_failure(rec)
    bad_state = not launch_ok or stop_outcome is not None
    if bad_state:
        rec["pass"] = False
    rec["launch_completed"] = launch_ok
    rec["outcome"] = stop_outcome or real_issues.classify_outcome(
        rc, launch_status, bool(rec["pass"]),
    )
    if rec["outcome"] == "infrastructure_failure":
        infra_failures.append(
            {
                "stage": f"implementer-{iteration}",
                "phase": "implementer",
                "launch_rc": rc,
                "status": launch_status or "launch-timeout",
            },
        )
    implementer_history.append(
        {
            "iter": iteration,
            "pass": rec["pass"],
            "attempt_accepted": False,
            "outcome": rec["outcome"],
            "launch_completed": launch_ok,
            "integrity_ok": rec.get("integrity_ok", True),
            "requirements": rec.get("requirements"),
            "requirement_progress": rec.get("requirement_progress"),
            "hidden_passed": rec["hidden_passed"],
            "hidden_total": rec["hidden_total"],
            "checks": rec["checks"],
            "launch_rc": rc,
            "launch_status": launch_status,
            "elapsed_ms": int(md.get("elapsed_ms") or 0),
            "turns": int(md.get("turns") or 0),
            "cost_usd": float(md.get("cost_usd") or 0.0),
        },
    )
    return rec, bad_state


def _run_review_stage(
    stage: dict[str, Any],
    task: dict[str, Any],
    args: argparse.Namespace,
    *,
    iteration: int,
    review_cycles: int,
    gates: list[str],
    context: dict[str, str],
    review_outputs: list[str],
    artifacts: dict[str, str],
    ws: Path,
    base_sha: str,
    run_out: Path,
    timeout: int,
    stage_history: list[dict[str, Any]],
    infra_failures: list[dict[str, Any]],
    gated_decisions: list[ReviewDecision],
    blocking_reasons: list[str],
) -> tuple[bool, bool, bool, dict[str, Any] | None]:
    is_gate = str(stage["name"]) in gates
    values = dict(context)
    values["previous_review"] = "\n\n".join(review_outputs)
    stage_prompt = format_prompt(stage["prompt_template"], values)
    if is_gate:
        stage_prompt += VERDICT_CONTRACT
    r_model, r_url, r_key = stage_target(stage, args)
    slot = str(stage.get("slot", "local"))
    call_name = f"{stage['name']}-{iteration}"
    stage_dir = run_out / "stages" / call_name
    src, st, sm = launch_stage(
        call_name,
        r_model,
        r_url,
        r_key,
        stage_prompt,
        stage.get("tools", "read,grep,find,ls"),
        ws,
        stage_dir,
        timeout,
        int(stage.get("max_turns", 0)),
    )
    terminal = None
    if is_gate:
        turn = role_chain.terminal_turn(stage_dir / "evidence.jsonl")
        st, terminal = (turn.text, turn.reason) if turn else ("", None)
    artifacts[str(stage["name"])] = st
    review_outputs.append(f"## {stage['name']}\n{st}")
    record = stage_record(
        str(stage["name"]),
        str(stage["name"]),
        "review",
        slot,
        r_model,
        src,
        sm,
        st,
    )
    record["round"] = review_cycles
    record["attempt"] = iteration
    record["call"] = call_name
    if is_gate:
        record["terminal_reason"] = terminal
        gate_terminal_ok = (
            src == 0
            and record["status"] == "completed"
            and sm.get("stop_reason") == "stop"
            and terminal == "stop"
        )
        decision = parse_review_decision(st) if gate_terminal_ok else "unclear"
        record.update(decision=decision, name=str(stage["name"]))
        gated_decisions.append(decision)
        if decision != "approve":
            reason = st.split("RETURN", 1)[-1].strip() if decision == "return" else "unclear decision"
            blocking_reasons.append(f"{stage['name']}: {brief_reason(reason)}")
    stage_history.append(record)
    round_had_cloud = slot == "cloud"
    if src != 0 or record["status"] != "completed":
        infra_failures.append(
            {
                "stage": str(stage["name"]),
                "round": iteration,
                "launch_rc": src,
                "status": record["status"],
            },
        )
        return False, False, round_had_cloud, None
    if any(flag in str(stage.get("tools", "")) for flag in ("write", "edit")):
        gate_rec = real_issues.evaluate(task, ws, base_sha, stage_dir)
        record["post_stage_pass"] = bool(gate_rec["pass"])
        stop_outcome = evaluation_failure(gate_rec)
        if not gate_rec["pass"] or stop_outcome:
            integrity_stop = stop_outcome == "integrity_violation"
            if integrity_stop:
                record["post_stage_outcome"] = "integrity_violation"
            if stop_outcome == "infrastructure_failure":
                infra_failures.append(
                    {
                        "stage": str(stage["name"]),
                        "phase": "review",
                        "launch_rc": 0,
                        "status": "evaluation-invalid",
                    },
                )
            reason = brief_reason(gate_rec.get("symptom_tail", ""))
            blocking_reasons.append(f"{stage['name']}: post-stage check failed; {reason}")
            return False, integrity_stop, round_had_cloud, gate_rec
        return True, False, round_had_cloud, gate_rec
    return True, False, round_had_cloud, None


def _run_review_round(
    post_stages: list[dict[str, Any]],
    task: dict[str, Any],
    args: argparse.Namespace,
    *,
    iteration: int,
    review_cycles: int,
    gates: list[str],
    artifacts: dict[str, str],
    ws: Path,
    base_sha: str,
    run_out: Path,
    timeout: int,
    stage_history: list[dict[str, Any]],
    infra_failures: list[dict[str, Any]],
    implementer_history: list[dict[str, Any]],
) -> tuple[bool, bool, bool, str, dict[str, Any] | None]:
    context = {
        "task_prompt": task["prompt"],
        "brief": artifacts.get("brief", ""),
        "diff": diff_text(ws, base_sha),
        "failure_tail": "",
    }
    review_outputs: list[str] = []
    gated_decisions: list[ReviewDecision] = []
    blocking_reasons: list[str] = []
    gate_ok = True
    integrity_stop = False
    round_had_cloud = False
    final_eval: dict[str, Any] | None = None
    for stage in post_stages:
        stage_ok, stage_integrity_stop, stage_cloud, gate_rec = _run_review_stage(
            stage,
            task,
            args,
            iteration=iteration,
            review_cycles=review_cycles,
            gates=gates,
            context=context,
            review_outputs=review_outputs,
            artifacts=artifacts,
            ws=ws,
            base_sha=base_sha,
            run_out=run_out,
            timeout=timeout,
            stage_history=stage_history,
            infra_failures=infra_failures,
            gated_decisions=gated_decisions,
            blocking_reasons=blocking_reasons,
        )
        round_had_cloud = round_had_cloud or stage_cloud
        if gate_rec is not None:
            final_eval = gate_rec
        if stage_integrity_stop:
            integrity_stop = True
        if not stage_ok:
            gate_ok = False
            break
    if integrity_stop or infra_failures:
        return False, True, round_had_cloud, "", final_eval
    if gate_ok and all(item == "approve" for item in gated_decisions):
        final_eval = real_issues.evaluate(task, ws, base_sha, run_out / "stages")
        stop_outcome = evaluation_failure(final_eval)
        accepted = not stop_outcome and bool(final_eval["pass"])
        implementer_history[-1]["attempt_accepted"] = accepted
        if stop_outcome == "infrastructure_failure":
            infra_failures.append({"stage": "final", "phase": "flow", "launch_rc": 0, "status": "evaluation-invalid"})
        if stop_outcome or accepted:
            return accepted, True, round_had_cloud, "", final_eval
        blocking_reasons.append(f"final check failed: {brief_reason(final_eval.get('symptom_tail', ''))}")
    gate_reason = "; ".join(blocking_reasons) or "stage check failed"
    feedback = "\n\n".join(review_outputs) + "\n\nREVIEW GATE RETURNED: " + gate_reason
    return False, False, round_had_cloud, feedback, final_eval


def _run_flow_loop(
    task: dict[str, Any],
    variant: dict[str, Any],
    args: argparse.Namespace,
    *,
    post_stages: list[dict[str, Any]] | None,
    gates: list[str],
    max_iters: int,
    timeout: int,
    ws: Path,
    base_sha: str,
    run_out: Path,
    artifacts: dict[str, str],
    brief_ok: bool,
    stage_history: list[dict[str, Any]],
    implementer_history: list[dict[str, Any]],
    infra_failures: list[dict[str, Any]],
) -> tuple[bool, int, int, int, dict[str, Any]]:
    accepted = False
    review_cycles = 0
    correction_requests = 0
    cloud_review_rounds = 0
    final_eval: dict[str, Any] = {}
    max_review_cycles = int(variant.get("max_review_cycles", 1 if post_stages else 0))
    feedback = ""
    iteration = 0
    while brief_ok and not accepted and iteration < max_iters and not infra_failures:
        iteration += 1
        if args.dry_run:
            implementer_history.append({"iter": iteration, "dry_run": True})
            continue
        rec, bad_state = _run_implementer_step(
            task,
            args,
            iteration=iteration,
            max_iters=max_iters,
            ws=ws,
            base_sha=base_sha,
            run_out=run_out,
            timeout=timeout,
            artifacts=artifacts,
            feedback=feedback,
            implementer_history=implementer_history,
            infra_failures=infra_failures,
        )
        final_eval = rec
        if bad_state:
            break
        if not rec["pass"]:
            feedback = rec.get("symptom_tail", "")
            continue
        if not post_stages or review_cycles >= max_review_cycles:
            accepted = not post_stages
            if accepted:
                implementer_history[-1]["attempt_accepted"] = True
            break
        review_cycles += 1
        accepted, should_stop, round_had_cloud, feedback, review_eval = _run_review_round(
            post_stages,
            task,
            args,
            iteration=iteration,
            review_cycles=review_cycles,
            gates=gates,
            artifacts=artifacts,
            ws=ws,
            base_sha=base_sha,
            run_out=run_out,
            timeout=timeout,
            stage_history=stage_history,
            infra_failures=infra_failures,
            implementer_history=implementer_history,
        )
        final_eval = review_eval if review_eval is not None else final_eval
        cloud_review_rounds += int(round_had_cloud)
        correction_requests += int(not accepted and not should_stop)
        if should_stop or review_cycles >= max_review_cycles:
            break
    return accepted, review_cycles, correction_requests, cloud_review_rounds, final_eval


def _finalize_implementer_history(
    implementer_history: list[dict[str, Any]],
    final_eval: dict[str, Any],
    infra_failures: list[dict[str, Any]],
    *,
    dry_run: bool,
) -> None:
    for item in implementer_history:
        if item.get("pass") and not item.get("attempt_accepted"):
            item["outcome"] = "non_convergence"
        item["pass"] = item.get("attempt_accepted", False)
    if final_eval and implementer_history and not dry_run:
        last = implementer_history[-1]
        for key in ("requirements", "requirement_progress", "integrity_ok"):
            last[key] = final_eval.get(key, last[key])
        if not last["integrity_ok"]:
            last.update({"outcome": "integrity_violation", "pass": False})
    if infra_failures and implementer_history:
        implementer_history[-1]["outcome"] = "infrastructure_failure"


def run_flow(
    scenario: dict[str, Any],
    variant_name: str,
    variant: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, Any]:
    real_tasks = real_issues.load_config(Path(scenario["_real_config"]))
    task_name = scenario["task"]
    if task_name not in real_tasks:
        msg = f"unknown real-issue task: {task_name}"
        raise ValueError(msg)
    task = real_tasks[task_name]
    role_tasks = (
        role_chain.load_config(Path(scenario["_role_config"]))
        if scenario.get("_role_config")
        else {}
    )
    run_out = (args.out / scenario["name"] / variant_name).resolve()
    post_stages = variant.get("review_stages")
    gates = validate_results.stage_names(post_stages)
    if (cached := _load_cached_flow(run_out / "eval.json", scenario["name"], variant_name, gates)) is not None:
        return cached
    run_out.mkdir(parents=True, exist_ok=True, mode=0o700)
    scratch = real_issues.scratch_root()
    scratch.mkdir(parents=True, exist_ok=True)
    max_iters = int(variant.get("max_iters", args.max_iters))
    timeout = int(args.iter_timeout)
    stage_history: list[dict[str, Any]] = []
    implementer_history: list[dict[str, Any]] = []
    infra_failures: list[dict[str, Any]] = []
    started = utc_now()
    files_modified: list[str] = []
    with tempfile.TemporaryDirectory(
        dir=scratch, prefix=f"flow-{scenario['name']}-",
    ) as tmp:
        ws = Path(tmp) / "ws"
        base_sha = real_issues.prepare_workspace(task, ws, truth=False)
        artifacts: dict[str, str] = {}
        brief_stage = variant.get("brief")
        brief_ok = (
            _run_brief_stage(
                brief_stage,
                role_tasks,
                args,
                ws=ws,
                run_out=run_out,
                timeout=timeout,
                artifacts=artifacts,
                stage_history=stage_history,
                infra_failures=infra_failures,
            )
            if brief_stage
            else True
        )
        max_review_cycles = int(
            variant.get("max_review_cycles", 1 if post_stages else 0),
        )
        accepted, review_cycles, correction_requests, cloud_review_rounds, final_eval = _run_flow_loop(
            task,
            variant,
            args,
            post_stages=post_stages,
            gates=gates,
            max_iters=max_iters,
            timeout=timeout,
            ws=ws,
            base_sha=base_sha,
            run_out=run_out,
            artifacts=artifacts,
            brief_ok=brief_ok,
            stage_history=stage_history,
            implementer_history=implementer_history,
            infra_failures=infra_failures,
        )
        files_modified = real_issues.modified_files(ws, base_sha) if not args.dry_run else []
    final = implementer_history[-1] if implementer_history and not args.dry_run else {}
    cloud_stages = [item for item in stage_history if item.get("slot") == "cloud"]
    cloud_review_stages = [
        item
        for item in stage_history
        if item.get("slot") == "cloud" and item.get("phase") == "review"
    ]
    total_elapsed_ms = sum(
        int(item.get("elapsed_ms") or 0)
        for item in [*implementer_history, *stage_history]
    )
    _finalize_implementer_history(
        implementer_history, final_eval, infra_failures, dry_run=bool(args.dry_run),
    )
    score_profile = scoring.summarize_run(
        [
            {
                "iter": item.get("iter"),
                "requirements": item.get("requirements"),
                "requirement_progress": item.get("requirement_progress"),
                "integrity_ok": item.get("integrity_ok", True),
                "outcome": item.get("outcome", "failed_checks"),
                "pass": item.get("pass", False),
            }
            for item in implementer_history
        ],
        max_iters=max_iters,
        task_kind="flow",
        max_review_cycles=max_review_cycles if post_stages else None,
        review_cycles=review_cycles,
        accepted=accepted,
        elapsed_ms=total_elapsed_ms,
        telemetry={
            "cloud_cost_usd": round(
                sum(float(item.get("cost_usd") or 0.0) for item in cloud_stages), 6,
            ),
            "cloud_stage_calls": len(cloud_stages),
        },
    )
    if score_profile["valid"] and not args.dry_run:
        score_profile["pass_at_n"] = bool(accepted)
        score_profile["review_efficiency"] = scoring.review_efficiency(
            accepted=bool(accepted),
            review_cycles=review_cycles,
            max_review_cycles=max_review_cycles if post_stages else None,
        )
    eval_doc: dict[str, Any] = {
        "task": scenario["name"],
        "variant": variant_name,
        "model": args.model,
        "base_url": args.base_url,
        "started_utc": started,
        "finished_utc": utc_now(),
        "dry_run": bool(args.dry_run),
        "accepted": bool(accepted),
        "pass_at_1": bool(score_profile["pass_at_1"]),
        "pass_at_n": bool(score_profile["pass_at_n"]),
        "iters": len(implementer_history),
        "repair_cycles": max(0, len(implementer_history) - 1),
        "review_cycles": review_cycles,
        "correction_requests": correction_requests,
        "outcome": (
            "solved"
            if accepted
            else "infrastructure_failure"
            if infra_failures
            else str(score_profile.get("outcome") or "non_convergence")
        ),
        "cloud_review_cycles": cloud_review_rounds,
        "cloud_review_stage_calls": len(cloud_review_stages),
        "cloud_stage_calls": len(cloud_stages),
        "cloud_cost_usd": round(
            sum(float(item.get("cost_usd") or 0.0) for item in cloud_stages), 6,
        ),
        "cloud_input_tokens": sum(
            int(item.get("input_tokens") or 0) for item in cloud_stages
        ),
        "cloud_output_tokens": sum(
            int(item.get("output_tokens") or 0) for item in cloud_stages
        ),
        "cloud_total_tokens": sum(
            int(item.get("total_tokens") or 0) for item in cloud_stages
        ),
        "infrastructure_failures": infra_failures,
        "iteration_budget": max_iters,
        "iteration_timeout_s": timeout,
        "stages": stage_history,
        "iteration_history": implementer_history,
        "score_profile": score_profile,
        "delivered_acceptance": score_profile["delivered_acceptance"],
        "best_partial_acceptance": score_profile["best_partial_acceptance"],
        "repair_efficiency": score_profile["repair_efficiency"],
        "review_efficiency": score_profile["review_efficiency"],
        "valid": score_profile["valid"] and not bool(infra_failures),
    }
    if final:
        eval_doc.update(
            {
                "checks": final_eval.get("checks"),
                "hidden_passed": final_eval.get("hidden_passed"),
                "hidden_total": final_eval.get("hidden_total"),
                "files_modified": files_modified,
            },
        )
    if not args.dry_run:
        eval_doc = real_issues.clean_json(eval_doc)
        (run_out / "eval.json").write_text(
            json.dumps(eval_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
    return eval_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path(os.environ.get("BENCH_FLOW_CONFIG", "")),
    )
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--variant", default="lean")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--api-key-file", type=Path)
    parser.add_argument("--cloud-model")
    parser.add_argument("--cloud-base-url")
    parser.add_argument("--cloud-api-key-file", type=Path)
    parser.add_argument("--max-iters", type=int, default=3)
    parser.add_argument("--iter-timeout", type=int, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.config or str(args.config) == "":
        print("--config or BENCH_FLOW_CONFIG is required", file=sys.stderr)
        return 2
    doc = load_flow_config(args.config)
    if args.scenario not in doc.get("scenarios", {}):
        print(f"unknown scenario: {args.scenario}", file=sys.stderr)
        return 2
    scenario = doc["scenarios"][args.scenario]
    variants = scenario.get("variants", {})
    if args.variant not in variants:
        print(f"unknown variant: {args.variant}", file=sys.stderr)
        return 2
    if not args.dry_run and (not args.out or not args.base_url or not args.model):
        parser.error(
            "--out, --base-url and --model are required unless --dry-run is used",
        )
    if args.out is None:
        args.out = Path("flow-results")
    result = run_flow(scenario, args.variant, variants[args.variant], args)
    if args.dry_run:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"flow {args.scenario} {args.variant}: accepted={result['accepted']} "
            f"iters={result['iters']} review_cycles={result['review_cycles']}",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
