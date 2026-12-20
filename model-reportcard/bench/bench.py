"""Run agentic benchmark tasks and grade hidden checks with stdlib only."""

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent
TASKS_ROOT = BENCH_ROOT / "tasks"
LAUNCH_SCRIPT = BENCH_ROOT.parent / "harness" / "pi" / "launch.py"
REPO_ROOT = BENCH_ROOT.parent.parent
DEFAULT_MAX_TOKENS = 32768
EVAL_TIMEOUT_SECONDS = 120
GIT_TIMEOUT_SECONDS = 30
SCORE_DIGITS = 4
MIN_SEED_FAILURES = 3
PRIVATE_MODE = 0o600
PRIVATE_DIR_MODE = 0o700
BENCH_EMAIL = "bench@example.invalid"
BENCH_USER = "bench"
CHECK_PATTERN = re.compile(
    r"^CHECK\s+(?P<name>\S+)\s+(?P<status>PASS|FAIL)(?:\s+(?P<detail>.*))?$",
)


@dataclass(frozen=True)
class TaskSpec:
    """One discovered benchmark task and its execution settings."""

    name: str
    directory: Path
    shell: str
    tools: str
    max_turns: int
    build_cmd: str
    hidden_cmd: str
    hidden_files: tuple[tuple[str, str], ...]
    read_only: bool
    min_seed_failures: int


@dataclass(frozen=True)
class RunSettings:
    """Supervisor settings shared by every task in one benchmark run."""

    base_url: str
    model: str
    max_turns: int | None
    max_tokens: int


@dataclass(frozen=True)
class SeedResult:
    """Outcome of one unmodified-seed verification."""

    task: str
    compiles: bool
    failed_checks: int
    hidden_total: int
    hidden_exit_code: int
    ok: bool


def config_string(config: dict[str, object], key: str) -> str:
    """Return a required non-empty string setting from one task config."""
    value = config.get(key)
    if not isinstance(value, str) or not value:
        message = f"task.json key {key!r} must be a non-empty string"
        raise ValueError(message)
    return value


def config_int(config: dict[str, object], key: str) -> int:
    """Return a required positive integer setting from one task config."""
    value = config.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        message = f"task.json key {key!r} must be a positive integer"
        raise ValueError(message)
    return value


def config_optional_int(config: dict[str, object], key: str, default: int) -> int:
    """Return an optional positive integer setting, defaulting when absent."""
    if key not in config:
        return default
    return config_int(config, key)


def config_bool(config: dict[str, object], key: str) -> bool:
    """Return an optional boolean setting, defaulting to false."""
    value = config.get(key, False)
    if not isinstance(value, bool):
        message = f"task.json key {key!r} must be a boolean"
        raise TypeError(message)
    return value


def config_hidden_files(
    config: dict[str, object],
    directory: Path,
) -> tuple[tuple[str, str], ...]:
    """Return contained hidden-source to workspace-destination pairs."""
    raw = config.get("hidden_files", {})
    if not isinstance(raw, dict):
        message = "task.json key 'hidden_files' must be an object"
        raise TypeError(message)
    hidden_root = (directory / "hidden").resolve()
    workspace_root = (directory / "workspace").resolve()
    pairs: list[tuple[str, str]] = []
    for source, destination in sorted(raw.items()):
        if not isinstance(source, str) or not isinstance(destination, str):
            message = "hidden_files keys and values must be strings"
            raise TypeError(message)
        source_path = (hidden_root / source).resolve()
        target_path = (workspace_root / destination).resolve()
        if not source_path.is_relative_to(hidden_root) or not source_path.is_file():
            message = f"hidden source is not a contained file: {source}"
            raise ValueError(message)
        if not target_path.is_relative_to(workspace_root):
            message = f"hidden destination escapes the workspace: {destination}"
            raise ValueError(message)
        pairs.append((source, destination))
    return tuple(pairs)


def load_task(directory: Path) -> TaskSpec:
    """Load and validate one task folder."""
    for required in ("prompt.md", "workspace", "hidden", "task.json"):
        if not (directory / required).exists():
            message = f"task {directory.name} has no {required}"
            raise ValueError(message)
    raw: object = json.loads((directory / "task.json").read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        message = f"task {directory.name} has no JSON object in task.json"
        raise TypeError(message)
    config: dict[str, object] = raw
    return TaskSpec(
        name=directory.name,
        directory=directory,
        shell=config_string(config, "shell"),
        tools=config_string(config, "tools"),
        max_turns=config_int(config, "max_turns"),
        build_cmd=config_string(config, "build_cmd"),
        hidden_cmd=config_string(config, "hidden_cmd"),
        hidden_files=config_hidden_files(config, directory),
        read_only=config_bool(config, "read_only"),
        min_seed_failures=config_optional_int(
            config,
            "min_seed_failures",
            MIN_SEED_FAILURES,
        ),
    )


def discover_tasks(root: Path) -> tuple[TaskSpec, ...]:
    """Return every valid task folder below one root, sorted by name."""
    if not root.is_dir():
        return ()
    specs: list[TaskSpec] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or not (directory / "task.json").is_file():
            continue
        specs.append(load_task(directory))
    return tuple(specs)


def parse_checks(text: str) -> dict[str, bool]:
    """Return the PASS or FAIL state of each structured CHECK line."""
    checks: dict[str, bool] = {}
    for line in text.splitlines():
        match = CHECK_PATTERN.match(line.strip())
        if match is None:
            continue
        checks[match.group("name")] = match.group("status") == "PASS"
    return checks


def write_private(path: Path, text: str) -> None:
    """Write one evaluation file with owner-only permissions."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PRIVATE_MODE)
    os.fchmod(descriptor, PRIVATE_MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


def git_command(workspace: Path, *arguments: str) -> None:
    """Run one git command in a workspace and fail on a non-zero exit."""
    result = subprocess.run(
        ["git", "-C", str(workspace), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        message = f"git {arguments[0]} failed: {result.stderr.strip()}"
        raise RuntimeError(message)


def prepare_workspace(task: TaskSpec, root: Path) -> Path:
    """Copy one seed into a fresh temporary git repository."""
    workspace = root / "workspace"
    shutil.copytree(task.directory / "workspace", workspace)
    git_command(workspace, "init", "-q")
    git_command(workspace, "config", "user.email", BENCH_EMAIL)
    git_command(workspace, "config", "user.name", BENCH_USER)
    git_command(workspace, "add", "-A")
    git_command(workspace, "commit", "-qm", "initial")
    return workspace


def git_output(workspace: Path, *arguments: str) -> str:
    """Return one git command's stdout from a workspace."""
    result = subprocess.run(
        ["git", "-C", str(workspace), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        message = f"git {arguments[0]} failed: {result.stderr.strip()}"
        raise RuntimeError(message)
    return result.stdout


def modified_paths(workspace: Path) -> tuple[str, ...]:
    """Return sorted unique paths changed in one workspace."""
    lines = git_output(workspace, "status", "--porcelain").splitlines()
    return tuple(sorted({line[3:].split(" -> ", 1)[-1] for line in lines}))


def copy_hidden_files(task: TaskSpec, workspace: Path) -> None:
    """Copy declared hidden files into their workspace destinations."""
    hidden_root = (task.directory / "hidden").resolve()
    workspace_root = workspace.resolve()
    for source, destination in task.hidden_files:
        source_path = (hidden_root / source).resolve()
        target_path = (workspace_root / destination).resolve()
        if not source_path.is_relative_to(
            hidden_root,
        ) or not target_path.is_relative_to(
            workspace_root,
        ):
            message = "a hidden file path escapes its declared folder"
            raise ValueError(message)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target_path)


def run_eval(shell: str, workspace: Path, command: str) -> tuple[int, str]:
    """Run one evaluation command inside the task's flake shell."""
    inner = f"cd {shlex.quote(str(workspace))} && {command}"
    # A login shell reloads the user profile and drops the Nix shell PATH, which
    # hides toolchains such as dotnet. A non-login shell keeps the flake PATH.
    argv = ["nix", "develop", f".#{shell}", "--command", "bash", "-c", inner]
    result = subprocess.run(
        argv,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=EVAL_TIMEOUT_SECONDS,
        check=False,
    )
    return result.returncode, result.stdout


def run_launch(
    task: TaskSpec,
    workspace: Path,
    run_out: Path,
    settings: RunSettings,
    prompt_path: Path | None = None,
) -> int:
    """Dispatch one task through Pi with the parent environment inherited."""
    prompt = task.directory / "prompt.md" if prompt_path is None else prompt_path
    turns = task.max_turns if settings.max_turns is None else settings.max_turns
    argv = [
        "nix",
        "develop",
        f".#{task.shell}",
        "--command",
        "python3",
        str(LAUNCH_SCRIPT),
        "--task",
        str(prompt),
        "--out",
        str(run_out),
        "--base-url",
        settings.base_url,
        "--model",
        settings.model,
        "--tools",
        task.tools,
        "--workspace",
        str(workspace),
        "--max-turns",
        str(turns),
        "--timeout",
        "0",
        "--max-tokens",
        str(settings.max_tokens),
    ]
    result = subprocess.run(
        argv,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode


def summarize_checks(checks: dict[str, bool]) -> tuple[int, int, float | None]:
    """Return passed count, total count, and the rounded score."""
    total = len(checks)
    passed = sum(1 for value in checks.values() if value)
    score = round(passed / total, SCORE_DIGITS) if total > 0 else None
    return passed, total, score


def build_record(
    task: TaskSpec,
    files_modified: tuple[str, ...],
    no_patch: bool,
    build_exit_code: int,
    hidden_exit_code: int,
    checks: dict[str, bool],
) -> dict[str, object]:
    """Return one sanitized evaluation record for a task run."""
    passed, total, score = summarize_checks(checks)
    return {
        "task": task.name,
        "shell": task.shell,
        "compiles": build_exit_code == 0,
        "no_patch": no_patch,
        "read_only": task.read_only,
        "read_only_clean": no_patch if task.read_only else None,
        "hidden_passed": passed,
        "hidden_total": total,
        "auto_score": score,
        "checks": checks,
        "files_modified": list(files_modified),
        "build_exit_code": build_exit_code,
        "hidden_exit_code": hidden_exit_code,
    }


def utc_stamp() -> str:
    """Return the current UTC time as an ISO-8601 string ending in Z."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def metadata_number(value: object) -> int | float:
    """Return one numeric metadata value, or zero when it is absent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value


def read_metadata(path: Path) -> dict[str, object]:
    """Return one per-iteration metadata object, or an empty object."""
    if not path.is_file():
        return {}
    raw: object = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else {}


def aggregate_metadata(
    records: tuple[dict[str, object], ...],
    iters: int,
) -> dict[str, object]:
    """Return final-run metadata with cumulative supervisor totals."""
    if not records:
        return {"iters": iters}
    aggregated = dict(records[-1])
    for key in (
        "elapsed_ms",
        "turns",
        "tool_calls",
        "tool_errors",
        "output_tokens",
        "reasoning_tokens",
        "cost_usd",
    ):
        aggregated[key] = sum(metadata_number(record.get(key)) for record in records)
    aggregated["started_utc"] = records[0].get("started_utc", "")
    aggregated["finished_utc"] = records[-1].get("finished_utc", "")
    aggregated["iters"] = iters
    return aggregated


def repair_prompt_text(compiles: bool, failing_checks: tuple[str, ...]) -> str:
    """Return a repair prompt with only build status and failing check names."""
    lines = ["## Candidate", "", f"compiles: {'PASS' if compiles else 'FAIL'}"]
    if failing_checks:
        lines.extend(("", "failing checks:"))
        lines.extend(f"- {name}" for name in failing_checks)
    return "\n".join(lines) + "\n"


def evaluate_task(
    task: TaskSpec,
    out: Path,
    settings: RunSettings,
    max_iters: int = 1,
) -> dict[str, object]:
    """Run one task with optional repair iterations and persist its record."""
    run_out = (out / task.name).resolve()
    run_out.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIR_MODE)
    history: list[dict[str, object]] = []
    metadata_records: list[dict[str, object]] = []
    evidence_chunks: list[str] = []
    compiles = False
    failing_checks: tuple[str, ...] = ()
    launch_code = 1
    with tempfile.TemporaryDirectory(prefix="bench-run-") as temp:
        temp_root = Path(temp)
        workspace = prepare_workspace(task, temp_root)
        for iteration in range(1, max_iters + 1):
            prompt_path: Path | None = None
            if iteration > 1:
                prompt_path = temp_root / f"repair-{iteration}.md"
                prompt_path.write_text(
                    repair_prompt_text(compiles, failing_checks),
                    encoding="utf-8",
                )
            iter_out = run_out / f"iter-{iteration}"
            iter_out.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIR_MODE)
            launch_code = run_launch(
                task,
                workspace,
                iter_out,
                settings,
                prompt_path,
            )
            print(f"bench: {task.name} iter {iteration} launch exit {launch_code}")
            files_modified = modified_paths(workspace)
            no_patch = not files_modified
            eval_workspace = temp_root / f"eval-{iteration}"
            shutil.copytree(workspace, eval_workspace)
            copy_hidden_files(task, eval_workspace)
            build_exit_code, _ = run_eval(task.shell, eval_workspace, task.build_cmd)
            hidden_exit_code, hidden_stdout = run_eval(
                task.shell,
                eval_workspace,
                task.hidden_cmd,
            )
            checks = parse_checks(hidden_stdout)
            passed, total, score = summarize_checks(checks)
            compiles = build_exit_code == 0
            failing_checks = tuple(
                sorted(name for name, ok in checks.items() if not ok),
            )
            history.append(
                {
                    "iter": iteration,
                    "compiles": compiles,
                    "hidden_passed": passed,
                    "hidden_total": total,
                    "auto_score": score,
                },
            )
            metadata_records.append(read_metadata(iter_out / "metadata.json"))
            evidence_path = iter_out / "evidence.jsonl"
            if evidence_path.is_file():
                evidence_chunks.append(evidence_path.read_text(encoding="utf-8"))
            record = build_record(
                task,
                files_modified,
                no_patch,
                build_exit_code,
                hidden_exit_code,
                checks,
            )
            solved = compiles and passed == total
            if solved or task.read_only or iteration == max_iters:
                break
    record["iters"] = iteration
    record["iteration_history"] = history
    record["launch_exit_code"] = launch_code
    aggregated = aggregate_metadata(tuple(metadata_records), iteration)
    write_private(
        run_out / "metadata.json",
        f"{json.dumps(aggregated, sort_keys=True)}\n",
    )
    write_private(run_out / "evidence.jsonl", "".join(evidence_chunks))
    write_private(run_out / "eval.json", f"{json.dumps(record, sort_keys=True)}\n")
    print(
        f"bench: {task.name} checks {record['hidden_passed']}/{record['hidden_total']} score {record['auto_score']}",
    )
    return record


def seed_verdict(
    read_only: bool,
    compiles: bool,
    hidden_exit_code: int,
    failed_checks: int,
    min_seed_failures: int = MIN_SEED_FAILURES,
) -> bool:
    """Return whether one seed meets its task's verification rule."""
    if not compiles or hidden_exit_code != 0:
        return False
    if read_only:
        # A read-only audit seed must keep every workspace integrity check green.
        return failed_checks == 0
    return failed_checks >= min_seed_failures


def verify_seed(task: TaskSpec) -> SeedResult:
    """Compile one unmodified seed and confirm its hidden checks behave."""
    with tempfile.TemporaryDirectory(prefix="bench-seed-") as temp:
        # A git-backed seed lets read-only tasks verify workspace integrity.
        workspace = prepare_workspace(task, Path(temp))
        copy_hidden_files(task, workspace)
        build_exit_code, _ = run_eval(task.shell, workspace, task.build_cmd)
        hidden_exit_code, hidden_stdout = run_eval(
            task.shell,
            workspace,
            task.hidden_cmd,
        )
    checks = parse_checks(hidden_stdout)
    failed = sum(1 for value in checks.values() if not value)
    return SeedResult(
        task=task.name,
        compiles=build_exit_code == 0,
        failed_checks=failed,
        hidden_total=len(checks),
        hidden_exit_code=hidden_exit_code,
        ok=seed_verdict(
            task.read_only,
            build_exit_code == 0,
            hidden_exit_code,
            failed,
            task.min_seed_failures,
        ),
    )


def verify_all(tasks: tuple[TaskSpec, ...]) -> int:
    """Verify every discovered seed and return the process exit code."""
    results = tuple(verify_seed(task) for task in tasks)
    for result in results:
        print(
            f"VERIFY {result.task}: build={'PASS' if result.compiles else 'FAIL'} "
            f"hidden_failures={result.failed_checks}/{result.hidden_total} "
            f"hidden_exit={result.hidden_exit_code} "
            f"verdict={'OK' if result.ok else 'FAIL'}",
        )
    all_ok = bool(results) and all(result.ok for result in results)
    print("ALL SEEDS VERIFIED" if all_ok else "SEED VERIFICATION FAILED")
    return 0 if all_ok else 1


def parse_task_names(text: str) -> tuple[str, ...]:
    """Return unique non-empty task names from one comma-separated value."""
    names = tuple(
        dict.fromkeys(part.strip() for part in text.split(",") if part.strip()),
    )
    if not names:
        message = "--tasks needs at least one task name"
        raise ValueError(message)
    return names


def select_tasks(
    tasks: tuple[TaskSpec, ...],
    name: str | None,
    all_tasks: bool,
    names: str | None = None,
) -> tuple[TaskSpec, ...]:
    """Return the requested task subset."""
    if all_tasks:
        return tasks
    if names is not None:
        requested = parse_task_names(names)
        by_name = {task.name: task for task in tasks}
        unknown = tuple(item for item in requested if item not in by_name)
        if unknown:
            message = f"unknown task: {', '.join(unknown)}"
            raise ValueError(message)
        return tuple(by_name[item] for item in requested)
    selected = tuple(task for task in tasks if task.name == name)
    if not selected:
        message = f"unknown task: {name}"
        raise ValueError(message)
    return selected


def run_selected(
    tasks: tuple[TaskSpec, ...],
    out: Path,
    settings: RunSettings,
    parallel: int,
    max_iters: int,
) -> tuple[dict[str, object], ...]:
    """Run selected tasks serially or in a bounded thread pool."""
    if parallel == 1:
        return tuple(evaluate_task(task, out, settings, max_iters) for task in tasks)
    with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as executor:
        futures = [
            executor.submit(evaluate_task, task, out, settings, max_iters)
            for task in tasks
        ]
        return tuple(future.result() for future in futures)


def build_parser() -> argparse.ArgumentParser:
    """Return the benchmark command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--task", metavar="NAME")
    mode.add_argument("--tasks", metavar="NAMES")
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--verify-seeds", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--max-iters", type=int, default=1)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one benchmark mode."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.parallel < 1:
        parser.error("--parallel must be an integer of at least one")
    if args.max_iters < 1:
        parser.error("--max-iters must be an integer of at least one")
    tasks = discover_tasks(TASKS_ROOT)
    if args.verify_seeds:
        return verify_all(tasks)
    if args.out is None or not args.base_url or not args.model:
        parser.error("--out, --base-url and --model are required for task runs")
    try:
        selected = select_tasks(tasks, args.task, args.all, args.tasks)
    except ValueError as exc:
        parser.error(str(exc))
    settings = RunSettings(
        base_url=args.base_url,
        model=args.model,
        max_turns=args.max_turns,
        max_tokens=args.max_tokens,
    )
    args.out.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIR_MODE)
    started_utc = utc_stamp()
    started_clock = time.monotonic()
    records = run_selected(
        selected,
        args.out,
        settings,
        args.parallel,
        args.max_iters,
    )
    finished_utc = utc_stamp()
    batch_minutes = round((time.monotonic() - started_clock) / 60, SCORE_DIGITS)
    summaries = [
        {
            key: record.get(key)
            for key in (
                "task",
                "compiles",
                "hidden_passed",
                "hidden_total",
                "auto_score",
                "iters",
                "launch_exit_code",
            )
        }
        for record in records
    ]
    batch = {
        "concurrency": args.parallel,
        "started_utc": started_utc,
        "finished_utc": finished_utc,
        "batch_minutes": batch_minutes,
        "tasks": summaries,
    }
    write_private(args.out / "batch.json", f"{json.dumps(batch, sort_keys=True)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
