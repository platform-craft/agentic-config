"""Agent-capacity probe: run the same task slice at several concurrency levels.

Quality comes from the suite evaluators, not raw token speed.  Each level
records pass counts, repair cycles, task wall time, and the UTC window for
later power joins.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
BENCH_DIR = Path(__file__).resolve().parent.parent
SUITES = Path(__file__).resolve().parent


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_level_command(
    args: argparse.Namespace, level: int, level_out: Path,
) -> list[str]:
    if args.suite == "polyglot":
        if not args.exercises:
            msg = "--exercises is required for the polyglot capacity probe"
            raise SystemExit(msg)
        argv = [
            str(SUITES / "polyglot.py"),
            "--suite",
            "hard24",
            "--exercises",
            args.exercises,
            "--out",
            str(level_out),
            "--base-url",
            args.base_url,
            "--model",
            args.model,
            "--max-iters",
            str(args.max_iters),
            "--iter-timeout",
            str(args.iter_timeout),
            "--parallel",
            str(level),
        ]
    else:
        if not args.role_config:
            msg = "--role-config is required for the role-chain capacity probe"
            raise SystemExit(msg)
        argv = [
            str(SUITES / "role_chain.py"),
            "--config",
            str(args.role_config),
            "--out",
            str(level_out),
            "--base-url",
            args.base_url,
            "--model",
            args.model,
            "--task-timeout",
            str(args.task_timeout),
            "--parallel",
            str(level),
        ]
        if args.tasks:
            argv.extend(["--tasks", args.tasks])
    return [sys.executable, *argv]


def summarize_level(
    level: int, eval_root: Path, start: str, end: str, wall_s: float,
) -> dict[str, Any]:
    tasks = []
    for path in sorted(eval_root.rglob("eval.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict) or "task" not in doc:
            continue
        history = doc.get("iteration_history") or []
        task_ms = sum(
            int(item.get("elapsed_ms") or 0)
            for item in history
            if isinstance(item, dict) and item.get("elapsed_ms") is not None
        )
        if task_ms == 0:
            task_ms = int(doc.get("elapsed_ms") or 0)
        tasks.append(
            {
                "task": doc.get("task"),
                "pass_at_1": bool(doc.get("pass_at_1", False)),
                "pass_at_n": bool(doc.get("pass_at_n", doc.get("pass", False))),
                "iters": int(doc.get("iters") or 1),
                "repair_cycles": int(doc.get("repair_cycles") or 0),
                "task_wall_s": round(task_ms / 1000.0, 2),
                "launch_status": doc.get("launch_status"),
            },
        )
    total = len(tasks)
    return {
        "concurrency": level,
        "tasks_total": total,
        "pass_at_1": sum(1 for item in tasks if item["pass_at_1"]),
        "pass_at_n": sum(1 for item in tasks if item["pass_at_n"]),
        "pass_at_1_pct": round(
            100.0 * sum(1 for item in tasks if item["pass_at_1"]) / total, 1,
        )
        if total
        else None,
        "pass_at_n_pct": round(
            100.0 * sum(1 for item in tasks if item["pass_at_n"]) / total, 1,
        )
        if total
        else None,
        "mean_iters": round(sum(item["iters"] for item in tasks) / total, 2)
        if total
        else None,
        "mean_repair_cycles": round(
            sum(item["repair_cycles"] for item in tasks) / total, 2,
        )
        if total
        else None,
        "summed_task_wall_s": round(sum(item["task_wall_s"] for item in tasks), 2),
        "window_start": start,
        "window_end": end,
        "wall_s": round(wall_s, 2),
        "tasks": tasks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite", choices=["polyglot", "role_chain"], default="polyglot",
    )
    parser.add_argument("--levels", default="4,8")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--api-key-file", type=Path)
    parser.add_argument("--exercises")
    parser.add_argument("--tasks")
    parser.add_argument("--role-config", type=Path)
    parser.add_argument("--max-iters", type=int, default=3)
    parser.add_argument("--iter-timeout", type=int, default=1200)
    parser.add_argument("--task-timeout", type=int, default=1200)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    levels = [int(value.strip()) for value in args.levels.split(",") if value.strip()]
    if not levels or any(level < 1 for level in levels):
        parser.error("--levels must contain positive integers")
    if not args.dry_run and (not args.out or not args.base_url or not args.model):
        parser.error(
            "--out, --base-url and --model are required unless --dry-run is used",
        )
    if args.dry_run:
        for level in levels:
            level_out = (args.out or Path("capacity-results")) / f"c{level}"
            print(" ".join(build_level_command(args, level, level_out)))
        return 0
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(os.environ)
    if args.api_key_file:
        env["PI_API_KEY"] = args.api_key_file.read_text(encoding="utf-8").strip()
    summaries = []
    for level in levels:
        level_out = args.out / f"c{level}"
        argv_level = build_level_command(args, level, level_out)
        start = utc_now()
        t0 = time.monotonic()
        rc = subprocess.run(argv_level, cwd=REPO_ROOT, env=env, check=False).returncode
        wall_s = time.monotonic() - t0
        end = utc_now()
        summary = summarize_level(level, level_out, start, end, wall_s)
        summary["exit_code"] = rc
        summaries.append(summary)
        (args.out / f"capacity-c{level}.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
        print(
            f"capacity c={level}: pass@1={summary['pass_at_1']}/{summary['tasks_total']} "
            f"pass@N={summary['pass_at_n']}/{summary['tasks_total']} wall={summary['wall_s']}s",
            flush=True,
        )
        if rc != 0:
            return rc
    (args.out / "capacity-summary.json").write_text(
        json.dumps(
            {"model": args.model, "suite": args.suite, "levels": summaries},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
