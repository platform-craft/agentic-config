"""Deterministic role-chain runner for private task fixtures.

Task repositories, refs, prompts, mutations, and check rules come from a local
JSON configuration.  An evaluation run uses one model dispatch per task and
scores the result with declarative checks.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

try:
    from . import scoring
except ImportError:
    import scoring

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCH_SCRIPT = REPO_ROOT / "model-reportcard" / "harness" / "pi" / "launch.py"
DEFAULT_TASK_TIMEOUT_S = 1200
_STATUS_PREFIX_LEN = 3
SCRATCH_ENV = "BENCH_ROLE_CHAIN_SCRATCH"
CITED_PATH_RE = re.compile(
    r"`((?:src|sql|docs|test|validator|unicode)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)`",
)
CHECK_KINDS = frozenset(
    {
        "read_only",
        "contains_all",
        "regexes_all",
        "regexes_any",
        "contains_and_regex",
        "lines_between",
        "words_between",
        "regex_count_equals",
        "modified_only_prefix",
        "modified_prefix_count_min",
        "finding_verdicts",
        "bad_cited_paths_zero",
    },
)


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def scratch_root() -> Path:
    value = os.environ.get(SCRATCH_ENV)
    if value:
        return Path(value)
    return Path(tempfile.gettempdir()) / "role-chain-bench"


def pi_bin_dir() -> str | None:
    matches = sorted(glob.glob("/nix/store/*-pi-1.10.0/bin"))
    return matches[-1] if matches else None


def git(ws: Path, args: list[str], check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-C", str(ws), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        msg = f"git {' '.join(args)} failed: {result.stderr[-400:]}"
        raise RuntimeError(msg)
    return result.stdout


def prepare_workspace(task: dict[str, Any], ws: Path) -> str:
    """Clone the fixture repo at its ref and apply hidden mutations."""
    ws.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--no-hardlinks",
            str(task["source_repo"]),
            str(ws),
        ],
        check=True,
    )
    git(ws, ["checkout", "--quiet", str(task["ref"])])
    for rel, old, new in task.get("mutations", []):
        target = ws / rel
        text = target.read_text(encoding="utf-8")
        if old not in text:
            msg = f"{task['name']}: mutation anchor not found in {rel}"
            raise RuntimeError(msg)
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
    git(ws, ["config", "user.email", "bench@example.invalid"])
    git(ws, ["config", "user.name", "bench"])
    if task.get("stale_docs_ref"):
        git(ws, ["checkout", "--quiet", str(task["stale_docs_ref"]), "--", "docs"])
        git(ws, ["add", "docs"])
        git(ws, ["commit", "-qm", "stale docs baseline"], check=False)
    git(ws, ["add", "-A"])
    git(ws, ["commit", "-qm", "role benchmark baseline"], check=False)
    return git(ws, ["rev-parse", "HEAD"]).strip()


def extract_final_text(evidence_path: Path) -> str:
    if not evidence_path.exists():
        return ""
    turns = []
    for line in evidence_path.read_text(
        encoding="utf-8", errors="replace",
    ).splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "turn_end":
            turns.append(event)
    for turn in reversed(turns):
        content = (turn.get("message") or {}).get("content") or []
        text = "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ).strip()
        if text:
            return text
    return ""


class TerminalTurn(NamedTuple):
    """Last assistant turn text and stop reason for a gated stage."""
    text: str
    reason: str | None


def terminal_turn(path: Path) -> TerminalTurn | None:
    """Return the last turn's unstripped text and reason in one read."""
    if not path.exists():
        return None
    turns = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "turn_end":
            turns.append(event)
    if not turns:
        return None
    message = turns[-1].get("message") or {}
    text = "".join(b.get("text", "") for b in message.get("content") or []
                   if isinstance(b, dict) and b.get("type") == "text").rstrip()
    reason = message.get("stopReason")
    return TerminalTurn(text, reason if isinstance(reason, str) else None)


def modified_files(ws: Path, base_sha: str) -> list[str]:
    names = set(git(ws, ["diff", "--name-only", base_sha]).splitlines())
    for line in git(ws, ["status", "--porcelain"]).splitlines():
        if len(line) > _STATUS_PREFIX_LEN and not line.startswith("?? "):
            names.add(line[_STATUS_PREFIX_LEN:].split(" -> ", 1)[-1])
    names.update(git(ws, ["ls-files", "--others", "--exclude-standard"]).splitlines())
    return sorted(name for name in names if name)


def docs_context(ws: Path, base_sha: str, files: list[str]) -> tuple[str, str]:
    doc_files = [name for name in files if name.startswith("docs/")]
    combined = "\n".join(
        (ws / name).read_text(encoding="utf-8", errors="replace")
        for name in doc_files
        if (ws / name).is_file()
    )
    diff = git(ws, ["diff", "-U0", base_sha, "--", *doc_files]) if doc_files else ""
    added = [
        line[1:]
        for line in diff.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    for name in files:
        if name.startswith("docs/") and (ws / name).is_file() and name not in doc_files:
            added.extend(
                (ws / name).read_text(encoding="utf-8", errors="replace").splitlines(),
            )
    return combined, "\n".join(added)


def flags_of(pattern: dict[str, Any]) -> int:
    return re.IGNORECASE if "i" in str(pattern.get("flags", "")) else 0


def _check_finding_verdicts(spec: dict[str, Any], text: str) -> bool:
    for fid, want in spec["expected"].items():
        match = re.search(rf"\b{fid}\b[^A-Z]*(CONFIRMED|REFUTED|DISPUTED)", text)
        if match is None or match.group(1) != want:
            return False
    return True


def _check_regex_count(spec: dict[str, Any], text: str) -> bool:
    flags = re.MULTILINE
    if "i" in str(spec.get("flags", "")):
        flags |= re.IGNORECASE
    return len(re.findall(spec["pattern"], text, flags)) == int(spec["count"])


def run_check(spec: dict[str, Any], ctx: dict[str, Any]) -> bool:
    kind = spec["kind"]
    text = ctx["texts"].get(spec.get("text", "final"), ctx["final"])
    handlers = {
        "read_only": lambda: len(ctx["modified"]) == 0,
        "contains_all": lambda: all(term in text for term in spec.get("terms", [])),
        "regexes_all": lambda: all(
            re.search(p["pattern"], text, flags_of(p)) for p in spec.get("patterns", [])
        ),
        "regexes_any": lambda: any(
            re.search(p["pattern"], text, flags_of(p)) for p in spec.get("patterns", [])
        ),
        "contains_and_regex": lambda: (
            all(term in text for term in spec.get("terms", []))
            and any(
                re.search(p["pattern"], text, flags_of(p))
                for p in spec.get("patterns", [])
            )
        ),
        "lines_between": lambda: (
            int(spec["min"])
            <= len([line for line in text.splitlines() if line.strip()])
            <= int(spec["max"])
        ),
        "words_between": lambda: int(spec["min"]) <= len(text.split()) <= int(spec["max"]),
        "regex_count_equals": lambda: _check_regex_count(spec, text),
        "modified_only_prefix": lambda: all(
            name.startswith(spec["prefix"]) for name in ctx["modified"]
        ),
        "modified_prefix_count_min": lambda: (
            sum(1 for name in ctx["modified"] if name.startswith(spec["prefix"]))
            >= int(spec["min"])
        ),
        "finding_verdicts": lambda: _check_finding_verdicts(spec, text),
        "bad_cited_paths_zero": lambda: all(
            (ctx["ws"] / path).exists()
            for path in set(CITED_PATH_RE.findall(ctx["added_docs"]))
        ),
    }
    handler = handlers.get(kind)
    if handler is None:
        msg = f"unknown check kind: {kind}"
        raise ValueError(msg)
    return handler()


def write_response(iter_dir: Path, text: str) -> None:
    iter_dir.mkdir(parents=True, exist_ok=True)
    (iter_dir / "metadata.json").write_text(
        json.dumps({"status": "completed", "turns": 1, "elapsed_ms": 1}) + "\n",
        encoding="utf-8",
    )
    event = {
        "type": "turn_end",
        "message": {"content": [{"type": "text", "text": text}]},
    }
    (iter_dir / "evidence.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")


def evaluate(
    task: dict[str, Any], ws: Path, base_sha: str, iter_dir: Path, *, launch_rc: int | None = None,
) -> dict[str, Any]:
    md_path = iter_dir / "metadata.json"
    md = json.loads(md_path.read_text(encoding="utf-8")) if md_path.exists() else {}
    text = extract_final_text(iter_dir / "evidence.jsonl")
    files = modified_files(ws, base_sha)
    docs, added_docs = docs_context(ws, base_sha, files)
    ctx = {
        "final": text,
        "modified": files,
        "ws": ws,
        "added_docs": added_docs,
        "texts": {"final": text, "docs": docs, "added_docs": added_docs},
    }
    checks: dict[str, bool] = {}
    specs: list[str] = []
    for spec in task.get("checks", []):
        checks[str(spec["id"])] = bool(run_check(spec, ctx))
        specs.append(str(spec["id"]))
    passed = all(checks.values())
    launch_status = md.get("status", "missing-metadata" if not md else "unknown")
    launch_completed = (launch_rc is None or launch_rc == 0) and launch_status == "completed" and md.get("stop_reason") != "error"
    outcome = "non_convergence" if launch_status in ("launch-timeout", "turn-limit") else "infrastructure_failure" if not launch_completed else ("solved" if passed else "failed_checks")
    passed = bool(passed and outcome == "solved")
    rec: dict[str, Any] = {
        "task": task["name"],
        "role": task["role"],
        "checks": checks,
        "hidden_passed": sum(1 for ok in checks.values() if ok),
        "hidden_total": len(checks),
        "auto_score": round(sum(1 for ok in checks.values() if ok) / len(checks), 4)
        if checks
        else 0.0,
        "pass": passed,
        "pass_at_1": passed,
        "pass_at_n": passed,
        "iters": 1,
        "repair_cycles": 0,
        "turns": int(md.get("turns") or 0),
        "tool_calls": int(md.get("tool_calls") or 0),
        "words": len(text.split()),
        "files_modified": files,
        "launch_status": launch_status,
        "launch_completed": launch_completed,
        "outcome": outcome,
        "host": os.environ.get("BENCH_HOST", "unrecorded"),
        "execution_mode": os.environ.get("BENCH_EXECUTION_MODE", "unrecorded"),
        "run_id": os.environ.get("BENCH_RUN_ID", "unrecorded"),
        "server_version": os.environ.get("BENCH_SERVER_VERSION", "").strip() or "unrecorded",
        "total_tokens": int(md.get("total_tokens") or 0),
        "cost_usd": float(md.get("cost_usd") or 0.0),
        "elapsed_ms": int(md.get("elapsed_ms") or 0),
    }
    profile = scoring.profile_from_checks(
        checks,
        task_kind="role_chain",
        max_iters=1,
        elapsed_ms=int(md.get("elapsed_ms") or 0),
        solved=passed,
        outcome=outcome,
        telemetry={
            "turns": int(md.get("turns") or 0),
            "tool_calls": int(md.get("tool_calls") or 0),
        },
    )
    scoring.add_profile_fields(rec, profile)
    return rec


def run_one(
    task: dict[str, Any],
    out: Path,
    base_url: str,
    model: str,
    task_timeout: int,
) -> dict[str, Any]:
    run_out = (out / task["name"]).resolve()
    if (run_out / "eval.json").exists():
        return json.loads((run_out / "eval.json").read_text(encoding="utf-8"))
    if (run_out / "metadata.json").exists() or (run_out / "evidence.jsonl").exists():
        msg = f"uncached run output already contains evidence: {run_out}"
        raise FileExistsError(msg)
    run_out.mkdir(parents=True, exist_ok=True, mode=0o700)
    scratch = scratch_root()
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=scratch, prefix=f"role-{task['name']}-",
    ) as tmp:
        ws = Path(tmp) / "ws"
        base_sha = prepare_workspace(task, ws)
        prompt_file = Path(tmp) / "prompt.md"
        prompt_file.write_text(
            f"# {task['name']}\n\nDimension: {task['role']}\n## Candidate\n\n"
            f"{task['prompt']}\n\n## Grading\n\n1. Auto.\n2. Auto.\n3. Auto.\n4. Auto.\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        pi_dir = pi_bin_dir()
        if pi_dir:
            env["PATH"] = f"{pi_dir}:{env.get('PATH', '')}"
        argv = [
            sys.executable,
            str(LAUNCH_SCRIPT),
            "--task",
            str(prompt_file),
            "--out",
            str(run_out),
            "--base-url",
            base_url,
            "--model",
            model,
            "--tools",
            task["tools"],
            "--workspace",
            str(ws),
            "--max-turns",
            str(task.get("max_turns", 0)),
            "--timeout",
            str(task_timeout),
            "--max-tokens",
            "32768",
        ]
        rc = subprocess.run(
            argv, cwd=REPO_ROOT, env=env, stdin=subprocess.DEVNULL, check=False,
        ).returncode
        rec = evaluate(task, ws, base_sha, run_out, launch_rc=rc)
        rec["model"] = model
        rec["launch_rc"] = rc
        rec["timeout_s"] = task_timeout
        rec["task_timeout_s"] = task_timeout
        rec["utc"] = utc_now()
        (run_out / "eval.json").write_text(
            json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
    print(
        f"role-chain [{task['role']:15s}] {task['name']:28s}: "
        f"{rec['hidden_passed']}/{rec['hidden_total']} pass={rec['pass']} "
        f"turns={rec['turns']} status={rec['launch_status']}",
        flush=True,
    )
    return rec


def load_config(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    tasks = doc.get("tasks")
    if not isinstance(tasks, dict):
        msg = "config needs a tasks object"
        raise TypeError(msg)
    base = path.resolve().parent
    for name, task in tasks.items():
        task["name"] = name
        repo = Path(task["source_repo"])
        if not repo.is_absolute():
            task["source_repo"] = str((base / repo).resolve())
    return tasks


def _verify_one_seed(name: str, task: dict[str, Any]) -> str:
    for spec in task.get("checks", []):
        if spec.get("kind") not in CHECK_KINDS:
            print(f"BAD {name}: unknown check kind {spec.get('kind')!r}")
            return "error"
    reference = task.get("reference")
    if not isinstance(reference, dict) or "response" not in reference:
        print(f"UNVERIFIED {name}: no reference response")
        return "unverified"
    with tempfile.TemporaryDirectory(dir=scratch_root(), prefix=f"seed-{name}-") as tmp:
        root = Path(tmp)
        ws = root / "ws"
        base_sha = prepare_workspace(task, ws)
        for rel, _old, new in task.get("mutations", []):
            target = ws / rel
            if not target.is_file() or new not in target.read_text(encoding="utf-8"):
                print(f"BAD {name}: mutation anchor missing in {rel}")
                return "error"
        if task.get("stale_docs_ref") and not (ws / "docs").is_dir():
            print(f"BAD {name}: stale docs fixture is missing")
            return "error"
        seed_iter = root / "seed-iter"
        write_response(seed_iter, "")
        seed_rec = evaluate(task, ws, base_sha, seed_iter)
    with tempfile.TemporaryDirectory(dir=scratch_root(), prefix=f"ref-{name}-") as tmp:
        root = Path(tmp)
        ws = root / "ws"
        base_sha = prepare_workspace(task, ws)
        for rel, content in reference.get("docs", {}).items():
            path = ws / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(content), encoding="utf-8")
        ref_iter = root / "ref-iter"
        write_response(ref_iter, str(reference["response"]))
        ref_rec = evaluate(task, ws, base_sha, ref_iter)
    if seed_rec["pass"] or not ref_rec["pass"]:
        print(f"BAD {name}: seed_pass={seed_rec['pass']} reference_checks={ref_rec['checks']}")
        return "bad"
    print(
        f"OK {name} role={task['role']} "
        f"mutations={len(task.get('mutations', []))} checks={len(task.get('checks', []))}",
    )
    return "verified"


def _verify_seeds(selected: list[str], tasks: dict[str, Any]) -> int:
    scratch_root().mkdir(parents=True, exist_ok=True)
    verified = bad = unverified = 0
    for name in selected:
        status = _verify_one_seed(name, tasks[name])
        if status == "error":
            return 1
        if status == "unverified":
            unverified += 1
        elif status == "bad":
            bad += 1
        else:
            verified += 1
    print(
        f"Verified {verified}/{len(selected)} role fixtures; bad={bad} unverified={unverified}",
    )
    return 0 if bad == 0 and unverified == 0 else 1


def _run_selected_tasks(
    selected: list[str],
    tasks: dict[str, Any],
    args: argparse.Namespace,
) -> int:
    if not args.out or not args.base_url or not args.model:
        print("--out, --base-url and --model are required for runs", file=sys.stderr)
        return 2
    if args.parallel < 1 or args.task_timeout < 0:
        print(
            "--parallel must be positive; --task-timeout must be zero or greater",
            file=sys.stderr,
        )
        return 2
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _run(name: str) -> dict[str, Any]:
        return run_one(
            tasks[name], args.out, args.base_url, args.model, args.task_timeout,
        )

    if args.parallel <= 1:
        for name in selected:
            _run(name)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel) as pool:
            futures = [pool.submit(_run, name) for name in selected]
            for future in concurrent.futures.as_completed(futures):
                future.result()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("BENCH_ROLE_CHAIN_CONFIG", "")),
    )
    parser.add_argument("--tasks")
    parser.add_argument(
        "--roles", default="architect,reviewer,review-defender,documenter",
    )
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--verify-seeds", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--task-timeout", type=int, default=DEFAULT_TASK_TIMEOUT_S)
    args = parser.parse_args(argv)
    if not args.config or str(args.config) == "":
        print("--config or BENCH_ROLE_CHAIN_CONFIG is required", file=sys.stderr)
        return 2
    tasks = load_config(args.config)
    if args.tasks:
        selected = [name.strip() for name in args.tasks.split(",") if name.strip()]
    else:
        wanted = {role.strip() for role in args.roles.split(",") if role.strip()}
        selected = [name for name, task in tasks.items() if task["role"] in wanted]
    for name in selected:
        if name not in tasks:
            print(f"unknown task: {name}", file=sys.stderr)
            return 2
    if args.list:
        for name in selected:
            task = tasks[name]
            print(
                f"{name:<30} role={task['role']:<15} ref={task.get('ref')} checks={len(task.get('checks', []))}",
            )
        return 0
    if args.verify_seeds:
        return _verify_seeds(selected, tasks)
    return _run_selected_tasks(selected, tasks, args)


if __name__ == "__main__":
    raise SystemExit(main())
