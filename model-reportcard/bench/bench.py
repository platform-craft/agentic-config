"""Run agentic benchmark tasks and grade hidden checks with stdlib only."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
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
) -> int:
    """Dispatch one task through Pi with the parent environment inherited."""
    turns = task.max_turns if settings.max_turns is None else settings.max_turns
    argv = [
        "nix",
        "develop",
        f".#{task.shell}",
        "--command",
        "python3",
        str(LAUNCH_SCRIPT),
        "--task",
        str(task.directory / "prompt.md"),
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


def evaluate_task(
    task: TaskSpec,
    out: Path,
    settings: RunSettings,
) -> dict[str, object]:
    """Run one task end to end and persist its evaluation record."""
    run_out = (out / task.name).resolve()
    run_out.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIR_MODE)
    with tempfile.TemporaryDirectory(prefix="bench-run-") as temp:
        workspace = prepare_workspace(task, Path(temp))
        launch_code = run_launch(task, workspace, run_out, settings)
        print(f"bench: {task.name} launch exit {launch_code}")
        files_modified = modified_paths(workspace)
        no_patch = not files_modified
        copy_hidden_files(task, workspace)
        build_exit_code, _ = run_eval(task.shell, workspace, task.build_cmd)
        hidden_exit_code, hidden_stdout = run_eval(
            task.shell,
            workspace,
            task.hidden_cmd,
        )
    checks = parse_checks(hidden_stdout)
    record = build_record(
        task,
        files_modified,
        no_patch,
        build_exit_code,
        hidden_exit_code,
        checks,
    )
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
) -> bool:
    """Return whether one seed meets its task's verification rule."""
    if not compiles or hidden_exit_code != 0:
        return False
    if read_only:
        # A read-only audit seed must keep every workspace integrity check green.
        return failed_checks == 0
    return failed_checks >= MIN_SEED_FAILURES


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


def select_tasks(
    tasks: tuple[TaskSpec, ...],
    name: str | None,
    all_tasks: bool,
) -> tuple[TaskSpec, ...]:
    """Return the requested task subset."""
    if all_tasks:
        return tasks
    selected = tuple(task for task in tasks if task.name == name)
    if not selected:
        message = f"unknown task: {name}"
        raise ValueError(message)
    return selected


def build_parser() -> argparse.ArgumentParser:
    """Return the benchmark command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--task", metavar="NAME")
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--verify-seeds", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--model")
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one benchmark mode."""
    parser = build_parser()
    args = parser.parse_args(argv)
    tasks = discover_tasks(TASKS_ROOT)
    if args.verify_seeds:
        return verify_all(tasks)
    if args.out is None or not args.base_url or not args.model:
        parser.error("--out, --base-url and --model are required for task runs")
    selected = select_tasks(tasks, args.task, args.all)
    settings = RunSettings(
        base_url=args.base_url,
        model=args.model,
        max_turns=args.max_turns,
        max_tokens=args.max_tokens,
    )
    for task in selected:
        evaluate_task(task, args.out, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
