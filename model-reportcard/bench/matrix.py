"""Plan and run the mainline benchmark matrix for one model.

The tracked matrix configuration selects task slices and budgets.  Private
fixture manifests and endpoints come from local configuration or arguments.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

try:
    import validate_results
except ImportError:  # pragma: no cover - package import path
    from . import validate_results

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = Path(__file__).resolve().parent
SUITES = BENCH_DIR / "suites"
LAUNCH = SUITES
_MIN_FREE_VRAM_GB = 2.5
_ESCALATION_CONCURRENCY = 2


def suite_script(name: str) -> Path:
    return SUITES / f"{name}.py"


def long_context_command(
    args: argparse.Namespace,
    role: str,
    concurrency: int,
    out: Path,
) -> list[str]:
    argv = [
        sys.executable,
        str(suite_script("long_context")),
        "--host",
        args.host,
        "--base-url",
        args.base_url,
        "--model",
        args.model,
        "--model-key",
        args.model_key or args.model,
        "--role",
        role,
        "--concurrency",
        str(concurrency),
        "--out-dir",
        str(out),
        "--execution-mode",
        args.execution_mode,
    ]
    if args.api_key_file:
        argv.extend(["--api-key-file", str(args.api_key_file)])
    return argv


def long_context_escalation_allowed(summary_path: Path) -> bool:
    """Allow c=2 only after stable c=1 results with measured memory headroom."""
    if not summary_path.is_file():
        return False
    try:
        doc = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    bands = doc.get("bands") or []
    supported = 0
    for band in bands:
        status = band.get("status")
        reason = str(band.get("reason") or "")
        if status == "unsupported" and reason.startswith("exceeds_advertised_max_len"):
            continue
        if status != "supported":
            return False
        if band.get("residency_changed"):
            return False
        free = band.get("vram_free_gb_after")
        if not isinstance(free, (int, float)) or free < _MIN_FREE_VRAM_GB:
            return False
        supported += 1
    return supported > 0


def _build_real_issue_commands(
    section: dict[str, Any],
    args: argparse.Namespace,
    *,
    out: Path,
    max_iters: int,
    iter_timeout: int,
    wanted: Callable[[str], bool],
) -> list[tuple[str, list[str]]]:
    commands: list[tuple[str, list[str]]] = []
    issue_tasks = section.get("real_issues", [])
    modes = section.get("real_modes", ["raw"])
    if issue_tasks and wanted("real_issues"):
        if not args.real_config:
            msg = "--real-config is required for the real-issues suite"
            raise SystemExit(msg)
        real_max_iters = int(section.get("real_max_iters", max_iters))
        real_iter_timeout = (
            int(section.get("real_iter_timeout_s", iter_timeout))
            if args.iter_timeout is None
            else iter_timeout
        )
        commands.extend(
            (
                "real_issues",
                [
                    sys.executable,
                    str(suite_script("real_issues")),
                    "--config",
                    str(args.real_config),
                    "--tasks",
                    str(task),
                    "--mode",
                    str(mode),
                    "--out",
                    str(out / "raw" / "real_issues" / str(mode) / str(task)),
                    "--base-url",
                    args.base_url,
                    "--model",
                    args.model,
                    "--max-iters",
                    str(real_max_iters),
                    "--iter-timeout",
                    str(real_iter_timeout),
                    "--parallel",
                    str(args.parallel),
                ],
            )
            for mode in modes
            for task in issue_tasks
        )
    return commands


def _build_flow_commands(
    section: dict[str, Any],
    args: argparse.Namespace,
    *,
    out: Path,
    max_iters: int,
    iter_timeout: int,
    wanted: Callable[[str], bool],
) -> list[tuple[str, list[str]]]:
    commands: list[tuple[str, list[str]]] = []
    flow_variants = section.get("flow_variants", [])
    flow_scenarios = section.get("flow_scenarios", [])
    if flow_variants and flow_scenarios and wanted("flow"):
        if not args.flow_config:
            msg = "--flow-config is required for the flow suite"
            raise SystemExit(msg)
        commands.extend(
            (
                "flow",
                [
                    sys.executable,
                    str(suite_script("flow")),
                    "--config",
                    str(args.flow_config),
                    "--scenario",
                    str(scenario),
                    "--variant",
                    str(variant),
                    "--out",
                    str(out / "raw" / "flow" / str(scenario) / str(variant)),
                    "--base-url",
                    args.base_url,
                    "--model",
                    args.model,
                    "--max-iters",
                    str(max_iters),
                    "--iter-timeout",
                    str(iter_timeout),
                    *(["--api-key-file", str(args.api_key_file)] if args.api_key_file else []),
                    *(["--cloud-model", args.cloud_model] if args.cloud_model else []),
                    *(["--cloud-base-url", args.cloud_base_url] if args.cloud_base_url else []),
                    *(["--cloud-api-key-file", str(args.cloud_api_key_file)] if args.cloud_api_key_file else []),
                ],
            )
            for scenario in flow_scenarios
            for variant in flow_variants
        )
    return commands


def _build_bank_a_commands(
    config: dict[str, Any],
    selected_suites: set[str] | None,
    args: argparse.Namespace,
    *,
    out: Path,
    max_iters: int,
    iter_timeout: int,
    task_timeout: int,
) -> list[tuple[str, list[str]]]:
    commands: list[tuple[str, list[str]]] = []

    def wanted(name: str) -> bool:
        return selected_suites is None or name in selected_suites

    def add(suite: str, argv: list[str]) -> None:
        commands.append((suite, [sys.executable, *argv]))

    section = config.get("bank_a", {})
    role_tasks = section.get("role_chain", [])
    if role_tasks and wanted("role_chain"):
        if not args.role_config:
            msg = "--role-config is required for the role-chain suite"
            raise SystemExit(msg)
        add(
            "role_chain",
            [
                str(suite_script("role_chain")),
                "--config",
                str(args.role_config),
                "--tasks",
                ",".join(role_tasks),
                "--out",
                str(out / "raw" / "role_chain"),
                "--base-url",
                args.base_url,
                "--model",
                args.model,
                "--task-timeout",
                str(task_timeout),
                "--parallel",
                str(args.parallel),
            ],
        )
    commands.extend(
        _build_real_issue_commands(
            section,
            args,
            out=out,
            max_iters=max_iters,
            iter_timeout=iter_timeout,
            wanted=wanted,
        ),
    )
    approval_probes = section.get("approval_probes", [])
    if approval_probes and wanted("approval"):
        if not args.real_config:
            msg = "--real-config is required for approval probes"
            raise SystemExit(msg)
        add(
            "approval",
            [
                str(suite_script("real_issues")),
                "--config",
                str(args.real_config),
                "--tasks",
                ",".join(approval_probes),
                "--mode",
                "raw",
                "--out",
                str(out / "raw" / "approval"),
                "--base-url",
                args.base_url,
                "--model",
                args.model,
                "--max-iters",
                "1",
                "--iter-timeout",
                str(iter_timeout),
                "--parallel",
                "1",
            ],
        )
    commands.extend(
        _build_flow_commands(
            section,
            args,
            out=out,
            max_iters=max_iters,
            iter_timeout=iter_timeout,
            wanted=wanted,
        ),
    )
    return commands


def _build_spec_and_polyglot_commands(
    section: dict[str, Any],
    args: argparse.Namespace,
    *,
    out: Path,
    max_iters: int,
    iter_timeout: int,
    wanted: Callable[[str], bool],
) -> list[tuple[str, list[str]]]:
    commands: list[tuple[str, list[str]]] = []
    spec_tasks = section.get("spec_tasks", [])
    for task in (spec_tasks if wanted("spec") else ()):
        spec_max_iters = int(section.get("spec_max_iters", max_iters))
        spec_iter_timeout = (
            int(section.get("spec_iter_timeout_s", iter_timeout))
            if args.iter_timeout is None
            else iter_timeout
        )
        commands.append(
            (
                "spec",
                [
                    sys.executable,
                    str(BENCH_DIR / "bench.py"),
                    "--tasks",
                    str(task),
                    "--out",
                    str(out / "raw" / "spec" / str(task)),
                    "--base-url",
                    args.base_url,
                    "--model",
                    args.model,
                    "--max-iters",
                    str(spec_max_iters),
                    "--iter-timeout",
                    str(spec_iter_timeout),
                    "--max-turns",
                    "0",
                    "--parallel",
                    str(args.parallel),
                ],
            ),
        )
    poly = section.get("polyglot_exercises", [])
    if poly and wanted("polyglot"):
        poly_max_iters = int(section.get("polyglot_max_iters", max_iters))
        poly_iter_timeout = (
            int(section.get("polyglot_iter_timeout_s", iter_timeout))
            if args.iter_timeout is None
            else iter_timeout
        )
        poly_argv = [
            sys.executable,
            str(suite_script("polyglot")),
            "--suite",
            "hard24",
            "--exercises",
            ",".join(poly),
            "--out",
            str(out / "raw" / "polyglot"),
            "--base-url",
            args.base_url,
            "--model",
            args.model,
            "--max-iters",
            str(poly_max_iters),
            "--iter-timeout",
            str(poly_iter_timeout),
            "--parallel",
            str(args.parallel),
        ]
        if section.get("polyglot_expected_manifest"):
            poly_argv.extend(
                [
                    "--expected-manifest",
                    str(section["polyglot_expected_manifest"]),
                ],
            )
        commands.append(("polyglot", poly_argv))
    return commands


def _build_bank_b_commands(
    config: dict[str, Any],
    selected_suites: set[str] | None,
    args: argparse.Namespace,
    *,
    out: Path,
    max_iters: int,
    iter_timeout: int,
    task_timeout: int,
) -> list[tuple[str, list[str]]]:
    def wanted(name: str) -> bool:
        return selected_suites is None or name in selected_suites

    def add(suite: str, argv: list[str]) -> None:
        commands.append((suite, [sys.executable, *argv]))

    section = config.get("bank_b", {})
    commands: list[tuple[str, list[str]]] = _build_spec_and_polyglot_commands(
        section,
        args,
        out=out,
        max_iters=max_iters,
        iter_timeout=iter_timeout,
        wanted=wanted,
    )
    pm_tasks = section.get("pm_tasks", [])
    if pm_tasks and wanted("pm_meeting"):
        pm_task_timeout = (
            int(section.get("pm_task_timeout_s", task_timeout))
            if args.task_timeout is None
            else task_timeout
        )
        add(
            "pm_meeting",
            [
                str(suite_script("pm_meeting")),
                "--tasks",
                ",".join(pm_tasks),
                "--out",
                str(out / "raw" / "pm_meeting"),
                "--base-url",
                args.base_url,
                "--model",
                args.model,
                "--task-timeout",
                str(pm_task_timeout),
                "--parallel",
                str(args.parallel),
            ],
        )
    roles = section.get("long_context_roles", [])
    if roles and wanted("long_context"):
        for role in roles:
            argv = long_context_command(
                args, str(role), 1, out / "raw" / "long_context",
            )
            commands.append(("long_context", argv))
    cap_levels = section.get("capacity_levels", [])
    if cap_levels and wanted("capacity"):
        add(
            "capacity",
            [
                str(suite_script("capacity")),
                "--suite",
                str(section.get("capacity_suite", "polyglot")),
                "--levels",
                ",".join(str(level) for level in cap_levels),
                "--exercises",
                ",".join(section.get("capacity_exercises", [])),
                "--out",
                str(out / "raw" / "capacity"),
                "--base-url",
                args.base_url,
                "--model",
                args.model,
                "--max-iters",
                str(max_iters),
                "--iter-timeout",
                str(iter_timeout),
                *(["--api-key-file", str(args.api_key_file)] if args.api_key_file else []),
            ],
        )
    ap = section.get("agentperf_concurrency", [])
    if ap and wanted("agentperf"):
        for concurrency in ap:
            add(
                "agentperf",
                [
                    str(suite_script("agentperf")),
                    "--base-url",
                    args.base_url,
                    "--model",
                    args.model,
                    "--concurrency",
                    str(concurrency),
                    "--out",
                    str(out / "raw" / "agentperf"),
                ],
            )
    return commands


def build_commands(
    config: dict[str, Any],
    bank: str,
    selected_suites: set[str] | None,
    args: argparse.Namespace,
) -> list[tuple[str, list[str]]]:
    defaults = config.get("defaults", {})
    max_iters = int(defaults.get("max_iters", 3))
    iter_timeout = int(
        defaults.get("iter_timeout_s", 1200)
        if args.iter_timeout is None
        else args.iter_timeout,
    )
    task_timeout = int(
        defaults.get("task_timeout_s", 1200)
        if args.task_timeout is None
        else args.task_timeout,
    )
    out = Path(args.out_dir) if args.out_dir else Path("matrix-results")
    commands: list[tuple[str, list[str]]] = []
    if bank in ("a", "all"):
        commands.extend(
            _build_bank_a_commands(
                config,
                selected_suites,
                args,
                out=out,
                max_iters=max_iters,
                iter_timeout=iter_timeout,
                task_timeout=task_timeout,
            ),
        )
    if bank in ("b", "all"):
        commands.extend(
            _build_bank_b_commands(
                config,
                selected_suites,
                args,
                out=out,
                max_iters=max_iters,
                iter_timeout=iter_timeout,
                task_timeout=task_timeout,
            ),
        )
    return commands


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=BENCH_DIR / "matrix.toml")
    parser.add_argument("--bank", choices=["a", "b", "all"], default="all")
    parser.add_argument("--suites", help="Comma-separated suite names to run")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--model-key")
    parser.add_argument(
        "--host", choices=["radiance", "strata", "basalt"], default="radiance",
    )
    parser.add_argument(
        "--execution-mode",
        choices=["solo", "packed", "unrecorded"],
        default="unrecorded",
    )
    parser.add_argument("--api-key-file", type=Path)
    parser.add_argument("--role-config", type=Path)
    parser.add_argument("--real-config", type=Path)
    parser.add_argument("--flow-config", type=Path)
    parser.add_argument("--cloud-model")
    parser.add_argument("--cloud-base-url")
    parser.add_argument("--cloud-api-key-file", type=Path)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--iter-timeout", type=int)
    parser.add_argument("--task-timeout", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run and (not args.base_url or not args.model):
        parser.error("--base-url and --model are required unless --dry-run is used")
    if not args.dry_run and args.out_dir is None:
        parser.error("--out-dir is required unless --dry-run is used")
    return args


def _run_suite_command(
    suite: str,
    cmd_argv: list[str],
    env: dict[str, str],
    watchdogs: dict[str, Any],
) -> int:
    print(f"== running {suite} ==", flush=True)
    timeout = watchdogs.get(suite)
    if not isinstance(timeout, int) or timeout <= 0:
        print(
            f"no positive watchdog configured for suite {suite}",
            file=sys.stderr,
        )
        return 2
    process = subprocess.Popen(
        cmd_argv,
        cwd=REPO_ROOT,
        env=env,
        start_new_session=True,
    )
    try:
        rc = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        print(
            f"suite {suite} exceeded watchdog {timeout}s; killing process group",
            file=sys.stderr,
        )
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(OSError):
                os.killpg(process.pid, sig)
            try:
                process.wait(timeout=10)
                break
            except subprocess.TimeoutExpired:
                continue
        rc = 124
    if rc == 0:
        validation = validate_results.validate_command_results(suite, cmd_argv)
        if not validation["ok"]:
            print(
                f"suite {suite} result validation failed: "
                + "; ".join(validation.get("errors") or []),
                file=sys.stderr,
            )
            rc = 2
    if rc != 0:
        print(f"suite {suite} failed with exit {rc}", file=sys.stderr)
    return rc


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    config = tomllib.loads(args.config.read_text(encoding="utf-8"))
    selected = (
        {name.strip() for name in args.suites.split(",") if name.strip()}
        if args.suites
        else None
    )
    commands = build_commands(config, args.bank, selected, args)
    if args.dry_run:
        for suite, cmd_argv in commands:
            print(f"[{suite}] " + " ".join(str(part) for part in cmd_argv))
        return 0
    env = dict(os.environ)
    if args.host == "radiance":
        env["BENCH_FLEET_GUARD"] = "radiance"
    env["BENCH_EXECUTION_MODE"] = args.execution_mode
    env["BENCH_HOST"] = args.host
    if args.api_key_file:
        env["PI_API_KEY"] = args.api_key_file.read_text(encoding="utf-8").strip()
    watchdogs = config.get("watchdogs") or {}
    levels = config.get("bank_b", {}).get("long_context_concurrency", [1])
    for suite, cmd_argv in commands:
        rc = _run_suite_command(suite, cmd_argv, env, watchdogs)
        if rc != 0:
            return rc
        if suite == "long_context" and _ESCALATION_CONCURRENCY in levels:
            role = cmd_argv[cmd_argv.index("--role") + 1]
            out = Path(args.out_dir)
            host_group = "radiance" if args.host == "radiance" else "local"
            model_key = args.model_key or args.model
            summary = (
                out
                / "raw"
                / "long_context"
                / host_group
                / model_key
                / f"long-context-{role}-c1.json"
            )
            if long_context_escalation_allowed(summary):
                c2_argv = long_context_command(
                    args, role, _ESCALATION_CONCURRENCY, out / "raw" / "long_context",
                )
                rc = _run_suite_command("long_context", c2_argv, env, watchdogs)
                if rc != 0:
                    return rc
            else:
                print(
                    f"skip long_context c=2 for {role}: c=1 stable headroom not measured",
                    flush=True,
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
