"""Run one Pi validation task and write sanitized evidence with stdlib only."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from validate_config import (
    ConfigResult,
    validate_config_files,
    validate_models_document,
)

PI_COMMAND = "pi"
PROVIDER = "student"
PI_ENV_NAME = "PI_API_KEY"
CANDIDATE_HEADING = "## Candidate"
DISPATCH_TIMEOUT_SECONDS = 900
DEFAULT_LIMIT = 50000
PI_FLAGS = (
    "--mode",
    "json",
    "--no-session",
    "--no-tools",
    "--no-builtin-tools",
    "--no-approve",
)
CHILD_ENV_NAMES = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", PI_ENV_NAME)
EVIDENCE_NAME = "evidence.jsonl"
METADATA_NAME = "metadata.json"


@dataclass(frozen=True)
class Completion:
    """The in-memory streams and outcome of one Pi process."""

    stdout: str
    stderr: str
    returncode: int | None
    status: str


@dataclass(frozen=True)
class RunRecord:
    """Supervisor metadata for one validation run."""

    task: str
    argv: tuple[str, ...]
    env_names: tuple[str, ...]
    prompt_sha256: str
    config_sha256: str
    limit: int
    status: str
    returncode: int | None
    stdout_events: int
    stdout_dropped: int
    stderr_lines: int


def extract_candidate_prompt(text: str) -> str:
    """Return only the body of the Candidate section as the prompt."""
    lines = text.splitlines()
    try:
        start = lines.index(CANDIDATE_HEADING)
    except ValueError:
        message = f"task has no {CANDIDATE_HEADING!r} heading"
        raise ValueError(message) from None
    end = start + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    return "\n".join(lines[start + 1 : end]).strip()


def build_argv(
    agent_dir: Path,
    model: str,
    prompt: str,
    pi_command: str = PI_COMMAND,
) -> list[str]:
    """Return the exact Pi argv for one non-interactive dispatch."""
    return [
        pi_command,
        *PI_FLAGS,
        "--provider",
        PROVIDER,
        "--model",
        model,
        "--agent-dir",
        str(agent_dir),
        "--",
        prompt,
    ]


def build_child_env(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a minimal child environment; callers record names, never values."""
    environ = os.environ if source is None else source
    return {name: environ[name] for name in CHILD_ENV_NAMES if name in environ}


def digest(text: str) -> str:
    """Return the SHA-256 digest of one text value."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def secret_in_streams(*streams: str, secret_value: str | None) -> bool:
    """Report whether a resolved secret appears in any captured stream."""
    if not secret_value:
        return False
    return any(secret_value in stream for stream in streams)


def select_json_events(stdout: str, limit: int) -> tuple[list[dict[str, object]], int]:
    """Keep only JSON object lines, up to the event cap, and count drops."""
    events: list[dict[str, object]] = []
    dropped = 0
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            dropped += 1
            continue
        if not isinstance(parsed, dict) or len(events) >= limit:
            dropped += 1
            continue
        events.append(parsed)
    return events, dropped


def dispatch(argv: list[str], env: dict[str, str], cwd: Path) -> Completion:
    """Run Pi once with an argument list and a timeout, capturing both streams."""
    try:
        done = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=DISPATCH_TIMEOUT_SECONDS,
            cwd=str(cwd),
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Completion("", "", None, "launch-timeout")
    except OSError as exc:
        return Completion("", exc.__class__.__name__, None, "launch-failed")
    return Completion(done.stdout, done.stderr, done.returncode, "completed")


def write_run_config(
    template_dir: Path,
    agent_dir: Path,
    base_url: str,
    model: str,
    secret_value: str | None,
) -> ConfigResult:
    """Write a per-run config and validate it before Pi starts."""
    settings_path = template_dir / "settings.json"
    models_path = template_dir / "models.json"
    checked = validate_config_files(settings_path, models_path, secret_value)
    if not checked.ok:
        return checked
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    models = json.loads(models_path.read_text(encoding="utf-8"))
    provider = models["providers"][PROVIDER]
    provider["baseUrl"] = base_url
    provider["models"][0]["id"] = model
    checked = validate_models_document(models, secret_value)
    if not checked.ok:
        return checked
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "settings.json").write_text(
        json.dumps(settings) + "\n",
        encoding="utf-8",
    )
    (agent_dir / "models.json").write_text(
        json.dumps(models, indent=2) + "\n",
        encoding="utf-8",
    )
    return ConfigResult(())


def write_private(path: Path, text: str) -> None:
    """Write one evidence file with owner-only permissions."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


def run(args: argparse.Namespace, template_dir: Path) -> int:
    """Dispatch one task and persist evidence only after secret validation."""
    if args.limit < 1:
        print("--limit must be a positive integer")
        return 2
    prompt = extract_candidate_prompt(args.task.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    secret_value = os.environ.get(PI_ENV_NAME)
    with tempfile.TemporaryDirectory(prefix="pi-run-") as temp:
        agent_dir = Path(temp) / "agent"
        checked = write_run_config(
            template_dir,
            agent_dir,
            args.base_url,
            args.model,
            secret_value,
        )
        if not checked.ok:
            for problem in checked.problems:
                print(problem)
            return 2
        argv = build_argv(agent_dir, args.model, prompt)
        env = build_child_env()
        completion = dispatch(argv, env, args.out)
        if secret_in_streams(
            completion.stdout,
            completion.stderr,
            secret_value=secret_value,
        ):
            print("resolved secret in captured streams; no evidence written")
            return 3
        events, dropped = select_json_events(completion.stdout, args.limit)
        config_text = (agent_dir / "models.json").read_text(encoding="utf-8")
        record = RunRecord(
            task=args.task.name,
            argv=tuple(argv),
            env_names=tuple(sorted(env)),
            prompt_sha256=digest(prompt),
            config_sha256=digest(
                config_text + args.model + str(args.limit) + digest(prompt),
            ),
            limit=args.limit,
            status=completion.status,
            returncode=completion.returncode,
            stdout_events=len(events),
            stdout_dropped=dropped,
            stderr_lines=len(completion.stderr.splitlines()),
        )
        evidence = "".join(f"{json.dumps(event, sort_keys=True)}\n" for event in events)
        write_private(args.out / EVIDENCE_NAME, evidence)
        write_private(
            args.out / METADATA_NAME,
            f"{json.dumps(asdict(record), sort_keys=True)}\n",
        )
    print(f"pi evidence: {args.out / EVIDENCE_NAME}, {args.out / METADATA_NAME}")
    return 0 if completion.status == "completed" and completion.returncode == 0 else 1


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one Pi validation task."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    args = parser.parse_args(argv)
    template_dir = Path(__file__).resolve().parent / "agent"
    try:
        return run(args, template_dir)
    except (OSError, ValueError) as exc:
        print(f"pi launch cannot run: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
