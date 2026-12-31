"""Run agentic benchmark tasks and grade hidden checks with stdlib only."""

import argparse
import concurrent.futures
import fnmatch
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

from suites import scoring
from suites.process import run_with_timeout

BENCH_ROOT = Path(__file__).resolve().parent
TASKS_ROOT = BENCH_ROOT / "tasks"
LAUNCH_SCRIPT = BENCH_ROOT.parent / "harness" / "pi" / "launch.py"
REPO_ROOT = BENCH_ROOT.parent.parent
DEFAULT_MAX_TOKENS = 32768
EVAL_TIMEOUT_SECONDS = 300
GIT_TIMEOUT_SECONDS = 30
SCORE_DIGITS = 4
MIN_SEED_FAILURES = 3
PRIVATE_MODE = 0o600
PRIVATE_DIR_MODE = 0o700
LEAN_SHELL = "bench-lean"
LEAN_STACK_SIZE_KB = "131072"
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
    allowed_prefixes: tuple[str, ...] = ()
    allowed_suffixes: tuple[str, ...] = ()
    protected_paths: tuple[str, ...] = ()
    expected_checks: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunSettings:
    """Supervisor settings shared by every task in one benchmark run."""

    base_url: str
    model: str
    max_turns: int | None
    max_tokens: int
    timeout: int = 0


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


def config_string_list(config: dict[str, object], key: str) -> tuple[str, ...]:
    """Return an optional string list setting from one task config."""
    raw = config.get(key, [])
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        message = f"task.json key {key!r} must be a list of strings"
        raise TypeError(message)
    return tuple(raw)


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
    integrity = config.get("integrity", {})
    if not isinstance(integrity, dict):
        message = "task.json key 'integrity' must be an object"
        raise TypeError(message)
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
        allowed_prefixes=config_string_list(integrity, "allowed_prefixes"),
        allowed_suffixes=config_string_list(integrity, "allowed_suffixes"),
        protected_paths=config_string_list(integrity, "protected_paths"),
        expected_checks=config_string_list(integrity, "expected_checks"),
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


def raw_check_names(text: str) -> tuple[str, ...]:
    """Return every structured check name in output order, including duplicates."""
    names: list[str] = []
    for line in text.splitlines():
        match = CHECK_PATTERN.match(line.strip())
        if match is not None:
            names.append(match.group("name"))
    return tuple(names)


def _check_modified_paths(task: TaskSpec, files_modified: tuple[str, ...]) -> list[str]:
    errors: list[str] = []
    for path in files_modified:
        candidate = Path(path)
        if candidate.is_absolute() or ".." in candidate.parts:
            errors.append(f"path escape: {path}")
            continue
        if any(fnmatch.fnmatch(path, pattern) for pattern in task.protected_paths):
            errors.append(f"protected path modified: {path}")
            continue
        if task.allowed_prefixes or task.allowed_suffixes:
            prefix_ok = not task.allowed_prefixes or any(
                path.startswith(prefix) for prefix in task.allowed_prefixes
            )
            suffix_ok = not task.allowed_suffixes or any(
                path.endswith(suffix) for suffix in task.allowed_suffixes
            )
            if not (prefix_ok and suffix_ok):
                errors.append(f"path outside allowed source set: {path}")
    return errors


def _check_expected_checks(
    task: TaskSpec,
    checks: dict[str, bool],
    check_names: tuple[str, ...],
    build_exit_code: int,
) -> list[str]:
    if not task.expected_checks:
        return []
    errors: list[str] = []
    duplicates = sorted(
        {name for name in check_names if check_names.count(name) > 1},
    )
    if duplicates:
        errors.append("duplicate check ids: " + ", ".join(duplicates))
    if build_exit_code == 0:
        expected = set(task.expected_checks)
        actual = set(checks)
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if missing:
            errors.append("missing check ids: " + ", ".join(missing))
        if extra:
            errors.append("unexpected check ids: " + ", ".join(extra))
    return errors


def check_integrity(
    task: TaskSpec,
    files_modified: tuple[str, ...],
    checks: dict[str, bool],
    check_names: tuple[str, ...],
    build_exit_code: int,
) -> list[str]:
    """Return integrity violations for paths and frozen check IDs."""
    return [
        *_check_modified_paths(task, files_modified),
        *_check_expected_checks(task, checks, check_names, build_exit_code),
    ]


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
    escape_error = "a hidden file path escapes its declared folder"
    for source, destination in task.hidden_files:
        source_path = (hidden_root / source).resolve()
        dest_path = Path(destination)
        if (
            not source_path.is_relative_to(hidden_root)
            or dest_path.is_absolute()
            or not dest_path.parts
            or ".." in dest_path.parts
        ):
            raise ValueError(escape_error)
        current = workspace_root
        for part in dest_path.parts[:-1]:
            current = current / part
            if current.is_symlink() or not current.resolve().is_relative_to(
                workspace_root,
            ):
                raise ValueError(escape_error)
        raw_target = workspace_root / dest_path
        if raw_target.is_symlink():
            raw_target.unlink()
        target_path = raw_target.resolve()
        if not target_path.is_relative_to(workspace_root):
            raise ValueError(escape_error)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target_path)


def run_eval(shell: str, workspace: Path, command: str) -> tuple[int, str]:
    """Run one evaluation command inside the task's flake shell."""
    inner = f"cd {shlex.quote(str(workspace))} && {command}"
    # A login shell reloads the user profile and drops the Nix shell PATH, which
    # hides toolchains such as dotnet. A non-login shell keeps the flake PATH.
    argv = ["nix", "develop", f".#{shell}", "--command", "bash", "-c", inner]
    result = run_with_timeout(
        argv,
        cwd=REPO_ROOT,
        env={**os.environ, "LEAN_STACK_SIZE_KB": LEAN_STACK_SIZE_KB} if shell == LEAN_SHELL else None,
        timeout=EVAL_TIMEOUT_SECONDS,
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
        str(settings.timeout),
        "--max-tokens",
        str(settings.max_tokens),
    ]
    if task.shell == LEAN_SHELL:
        argv.append("--lean-spec")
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
        "input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "total_tokens",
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
    profile_iterations: list[dict[str, object]] = []
    metadata_records: list[dict[str, object]] = []
    cumulative_wall_ms = 0
    evidence_chunks: list[str] = []
    compiles = False
    failing_checks: tuple[str, ...] = ()
    launch_code = 1
    with tempfile.TemporaryDirectory(prefix="bench-run-") as temp:
        temp_root = Path(temp)
        workspace = prepare_workspace(task, temp_root)
        for iteration in range(1, max_iters + 1):
            iter_start = time.monotonic()
            prompt_path: Path | None = None
            if iteration > 1:
                prompt_path = temp_root / f"repair-{iteration}.md"
                prompt_path.write_text(
                    repair_prompt_text(compiles, failing_checks),
                    encoding="utf-8",
                )
            iter_out = run_out / f"iter-{iteration}"
            iter_out.mkdir(parents=True, exist_ok=False, mode=PRIVATE_DIR_MODE)
            launch_code = run_launch(
                task,
                workspace,
                iter_out,
                settings,
                prompt_path,
            )
            print(f"bench: {task.name} iter {iteration} launch exit {launch_code}")
            iter_md = read_metadata(iter_out / "metadata.json")
            launch_status = str(
                iter_md.get("status", "completed" if iter_md else "missing-metadata"),
            )
            stop_reason = iter_md.get("stop_reason")
            launch_completed = (
                launch_code == 0
                and launch_status == "completed"
                and stop_reason != "error"
            )
            files_modified = modified_paths(workspace)
            no_patch = not files_modified
            eval_workspace = temp_root / f"eval-{iteration}"
            shutil.copytree(
                workspace,
                eval_workspace,
                symlinks=True,
                ignore=shutil.ignore_patterns(".sandbox"),
            )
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
            integrity_errors = check_integrity(
                task,
                files_modified,
                checks,
                raw_check_names(hidden_stdout),
                build_exit_code,
            )
            integrity_ok = not integrity_errors
            failing_checks = tuple(
                sorted(name for name, ok in checks.items() if not ok),
            )
            history_entry = {
                "iter": iteration,
                "compiles": compiles,
                "hidden_passed": passed,
                "hidden_total": total,
                "auto_score": score,
            }
            if (
                task.allowed_prefixes
                or task.allowed_suffixes
                or task.protected_paths
                or task.expected_checks
            ):
                history_entry["integrity_ok"] = integrity_ok
                history_entry["integrity_errors"] = list(integrity_errors)
            history.append(history_entry)
            solved_now = (
                launch_completed
                and integrity_ok
                and compiles
                and hidden_exit_code == 0
                and total > 0
                and passed == total
            )
            if not integrity_ok:
                outcome = "integrity_violation"
                solved_now = False
            elif launch_status in ("launch-timeout", "turn-limit"):
                outcome = "non_convergence"
                solved_now = False
            elif not launch_completed:
                outcome = "infrastructure_failure"
                solved_now = False
            else:
                outcome = "solved" if solved_now else "failed_checks"
            iter_wall_ms = int((time.monotonic() - iter_start) * 1000)
            cumulative_wall_ms += iter_wall_ms
            profile_iterations.append(
                {
                    "iter": iteration,
                    "requirements": checks,
                    "integrity_ok": integrity_ok,
                    "outcome": outcome,
                    "pass": solved_now,
                    "elapsed_ms": iter_wall_ms,
                    "cumulative_elapsed_ms": cumulative_wall_ms,
                },
            )
            metadata_records.append(iter_md)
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
            record["integrity_ok"] = integrity_ok
            record["integrity_errors"] = list(integrity_errors)
            solved = solved_now
            if solved or task.read_only or iteration == max_iters:
                break
            if outcome in {"infrastructure_failure", "integrity_violation"}:
                break
    record["iters"] = iteration
    record["repair_cycles"] = max(0, iteration - 1)
    record["iteration_timeout_s"] = settings.timeout
    record["iteration_history"] = history
    record["launch_exit_code"] = launch_code
    record["model"] = settings.model
    record["base_url"] = settings.base_url
    record["fixture_version"] = "bench-task-v1"
    record["execution_mode"] = os.environ.get("BENCH_EXECUTION_MODE", "unrecorded")
    record["host"] = os.environ.get("BENCH_HOST", "unrecorded")
    record["run_id"] = os.environ.get("BENCH_RUN_ID", "unrecorded")
    record["server_version"] = os.environ.get("BENCH_SERVER_VERSION", "").strip() or "unrecorded"
    aggregated = aggregate_metadata(tuple(metadata_records), iteration)
    profile = scoring.summarize_run(
        profile_iterations,
        max_iters=max_iters,
        task_kind="bench",
        elapsed_ms=cumulative_wall_ms if profile_iterations else None,
        telemetry={
            "turns": int(aggregated.get("turns") or 0),
            "tool_calls": int(aggregated.get("tool_calls") or 0),
            "total_tokens": int(aggregated.get("total_tokens") or 0),
            "cost_usd": float(aggregated.get("cost_usd") or 0.0),
        },
    )
    scoring.add_profile_fields(record, profile)
    record["outcome"] = profile.get("outcome")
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
    parser.add_argument("--iter-timeout", type=int, default=1200)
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
    if args.iter_timeout < 0:
        parser.error("--iter-timeout must be zero or greater")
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
        timeout=args.iter_timeout,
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
