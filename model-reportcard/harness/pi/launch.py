"""Run one Pi validation task and write sanitized evidence with stdlib only."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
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
DEFAULT_LIMIT = 50000
DEFAULT_MAX_TOKENS = 32768
DEFAULT_TOOLS = "none"
POLL_SECONDS = 0.5
TERMINATE_GRACE_POLLS = 10
GIT_STATUS_TIMEOUT_SECONDS = 30
# Flags present on every dispatch, whatever the tool mode.
PI_FLAGS = (
    "--mode",
    "json",
    "--no-session",
    "--no-approve",
    "--no-context-files",
    "--no-mcp",
    "--no-prompt-templates",
)
# Flags present only when the tool mode is "none".
NO_TOOLS_FLAGS = ("--no-tools", "--no-builtin-tools")
SYSTEM_PROMPT = (
    "You are answering one evaluation task directly in text. "
    "No filesystem, shell, or external tools are available in this session. "
    "Use only the prompt and any inline task attachments provided by the user."
)
TOOL_SYSTEM_PROMPT = (
    "You are working inside a local repository workspace. "
    "Use the available tools to inspect files, run checks, and complete the task accurately. "
    "Follow every constraint in the prompt."
)
TELEMETRY_EVENT_TYPES = frozenset({"message_update", "turn_end", "message_end"})
ASSET_LINK_RE = re.compile(r"\]\((assets/[^)]+)\)")
CHILD_ENV_NAMES = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", PI_ENV_NAME)
EVIDENCE_NAME = "evidence.jsonl"
METADATA_NAME = "metadata.json"


@dataclass(frozen=True)
class Completion:
    """The in-memory streams, outcome and delivery telemetry of one Pi process."""

    stdout: str
    stderr: str
    returncode: int | None
    status: str
    started_utc: str = ""
    finished_utc: str = ""
    elapsed_ms: int = 0
    ttft_ms: int | None = None


@dataclass(frozen=True)
class EventMetrics:
    """Token and timing totals summed from one run's turn_end events."""

    turns: int
    duration_ms: int
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    total_tokens: int
    cost_usd: float
    tool_calls: int
    tool_errors: int
    output_tok_per_s: float | None
    stop_reason: str | None
    served_model: str | None


@dataclass(frozen=True)
class RunRecord:
    """Supervisor metadata for one validation run."""

    task: str
    argv: tuple[str, ...]
    env_names: tuple[str, ...]
    prompt_sha256: str
    config_sha256: str
    limit: int
    max_tokens: int
    status: str
    returncode: int | None
    stdout_events: int
    stdout_dropped: int
    stderr_lines: int
    started_utc: str
    finished_utc: str
    elapsed_ms: int
    ttft_ms: int | None
    turns: int
    duration_ms: int
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    total_tokens: int
    cost_usd: float
    tool_calls: int
    tool_errors: int
    output_tok_per_s: float | None
    stop_reason: str | None
    served_model: str | None
    attached_assets: tuple[str, ...]
    tools: str
    max_turns: int
    files_modified: tuple[str, ...]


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


def attach_linked_assets(prompt: str, task_dir: Path) -> tuple[str, tuple[str, ...]]:
    """Return the prompt with inline content for each contained linked asset."""
    assets_root = (task_dir / "assets").resolve()
    seen: set[str] = set()
    attached: list[tuple[str, str]] = []
    for match in ASSET_LINK_RE.finditer(prompt):
        rel = match.group(1)
        if rel in seen:
            continue
        seen.add(rel)
        path = task_dir / rel
        resolved = path.resolve()
        if (
            path.is_symlink()
            or not resolved.is_relative_to(assets_root)
            or not resolved.is_file()
        ):
            message = f"linked asset is not a contained regular file: {rel}"
            raise ValueError(message)
        attached.append((rel, resolved.read_text(encoding="utf-8").rstrip()))
    additions = "".join(
        f"\n\n---\n### Attachment: {rel}\n\n{content}" for rel, content in attached
    )
    return prompt + additions, tuple(rel for rel, _ in attached)


def build_argv(
    agent_dir: Path,
    model: str,
    prompt: str,
    pi_command: str = PI_COMMAND,
    tools: str = DEFAULT_TOOLS,
) -> list[str]:
    """Return the exact Pi argv for one non-interactive dispatch."""
    flags = list(PI_FLAGS)
    system_prompt = SYSTEM_PROMPT
    if tools == DEFAULT_TOOLS:
        flags.extend(NO_TOOLS_FLAGS)
    else:
        flags.extend(("--tools", tools))
        system_prompt = TOOL_SYSTEM_PROMPT
    return [
        pi_command,
        *flags,
        "--system-prompt",
        system_prompt,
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


def int_value(value: object) -> int:
    """Return an integer telemetry value, or zero when it is absent."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def str_value(value: object) -> str | None:
    """Return a string telemetry value, or None when it is absent."""
    return value if isinstance(value, str) else None


def float_value(value: object) -> float:
    """Return a numeric telemetry value, or zero when it is absent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def summarize_events(events: list[dict[str, object]]) -> EventMetrics:
    """Sum delivery telemetry across every turn_end event."""
    turns = 0
    duration_ms = 0
    input_tokens = 0
    output_tokens = 0
    reasoning_tokens = 0
    cache_read_tokens = 0
    cache_write_tokens = 0
    total_tokens = 0
    cost_usd = 0.0
    tool_calls = 0
    tool_errors = 0
    stop_reason: str | None = None
    served_model: str | None = None
    for event in events:
        if event.get("type") != "turn_end":
            continue
        message = event.get("message")
        if not isinstance(message, dict):
            continue
        usage = message.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        turns += 1
        duration_ms += int_value(message.get("durationMs"))
        input_tokens += int_value(usage.get("input"))
        output_tokens += int_value(usage.get("output"))
        reasoning_tokens += int_value(usage.get("reasoning"))
        cache_read_tokens += int_value(usage.get("cacheRead"))
        cache_write_tokens += int_value(usage.get("cacheWrite"))
        total_tokens += int_value(usage.get("totalTokens"))
        cost = usage.get("cost")
        if isinstance(cost, dict):
            cost_usd += float_value(cost.get("total"))
        content = message.get("content")
        if isinstance(content, list):
            tool_calls += sum(
                1
                for block in content
                if isinstance(block, dict) and block.get("type") == "toolCall"
            )
        tool_results = event.get("toolResults")
        if isinstance(tool_results, list):
            tool_errors += sum(
                1
                for result in tool_results
                if isinstance(result, dict) and result.get("isError")
            )
        stop_reason = str_value(message.get("stopReason"))
        served_model = str_value(message.get("model"))
    output_tok_per_s = (
        round(output_tokens / (duration_ms / 1000.0), 2) if duration_ms > 0 else None
    )
    return EventMetrics(
        turns=turns,
        duration_ms=duration_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        total_tokens=total_tokens,
        cost_usd=round(cost_usd, 6),
        tool_calls=tool_calls,
        tool_errors=tool_errors,
        output_tok_per_s=output_tok_per_s,
        stop_reason=stop_reason,
        served_model=served_model,
    )


def utc_stamp() -> str:
    """Return the current UTC time as an ISO-8601 string ending in Z."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def json_object(line: str) -> dict[str, object] | None:
    """Return the JSON object on one stdout line, or None for other text."""
    try:
        parsed: object = json.loads(line)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        return parsed
    return None


def is_telemetry_line(line: str) -> bool:
    """Report whether a stdout line is a JSON event that marks delivery."""
    event = json_object(line)
    return event is not None and event.get("type") in TELEMETRY_EVENT_TYPES


def is_turn_end_line(line: str) -> bool:
    """Report whether a stdout line is a completed-turn event."""
    event = json_object(line)
    return event is not None and event.get("type") == "turn_end"


class StreamCollector:
    """Collect child streams and enforce the live turn cap."""

    def __init__(
        self,
        process: subprocess.Popen[str],
        start: float,
        max_turns: int,
    ) -> None:
        """Hold one child process and its output buffers."""
        self.process = process
        self.start = start
        self.max_turns = max_turns
        self.stdout: list[str] = []
        self.stderr: list[str] = []
        self.ttft_ms: int | None = None
        self.turn_limit_hit = False

    def read_stdout(self) -> None:
        """Collect stdout lines, note TTFT and stop at the turn cap."""
        stream = self.process.stdout
        if stream is None:
            return
        seen_turns = 0
        for line in stream:
            self.stdout.append(line)
            if self.ttft_ms is None and is_telemetry_line(line):
                self.ttft_ms = int((time.monotonic() - self.start) * 1000)
            if self.max_turns > 0 and is_turn_end_line(line):
                seen_turns += 1
                if seen_turns >= self.max_turns:
                    self.turn_limit_hit = True
                    self.process.terminate()
                    break

    def read_stderr(self) -> None:
        """Drain stderr so the child never blocks on a full pipe."""
        stream = self.process.stderr
        if stream is None:
            return
        self.stderr.extend(stream)


def dispatch(
    argv: list[str],
    env: dict[str, str],
    cwd: Path,
    timeout: int = 0,
    max_turns: int = 0,
) -> Completion:
    """Stream one Pi run and enforce the wall-time and turn limits."""
    started_utc = utc_stamp()
    start = time.monotonic()
    status = "completed"
    try:
        process = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=str(cwd),
            env=env,
        )
    except OSError as exc:
        return Completion(
            stdout="",
            stderr=exc.__class__.__name__,
            returncode=None,
            status="launch-failed",
            started_utc=started_utc,
            finished_utc=utc_stamp(),
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )
    collector = StreamCollector(process, start, max_turns)
    stdout_thread = threading.Thread(target=collector.read_stdout)
    stderr_thread = threading.Thread(target=collector.read_stderr)
    stdout_thread.start()
    stderr_thread.start()
    # Each timed-out poll represents one POLL_SECONDS slice of child runtime,
    # so limits are accounted by poll count rather than a wall-clock deadline.
    polls_left = int(timeout / POLL_SECONDS) if timeout > 0 else 0
    grace_polls = 0
    while True:
        try:
            process.wait(timeout=POLL_SECONDS)
            break
        except subprocess.TimeoutExpired:
            if collector.turn_limit_hit and grace_polls == 0:
                grace_polls = TERMINATE_GRACE_POLLS
            if grace_polls > 0:
                grace_polls -= 1
                if grace_polls == 0:
                    process.kill()
                    process.wait()
                    break
                continue
            if polls_left > 0:
                polls_left -= 1
                if polls_left == 0:
                    process.kill()
                    process.wait()
                    status = "launch-timeout"
                    break
    stdout_thread.join()
    stderr_thread.join()
    if collector.turn_limit_hit:
        status = "turn-limit"
    return Completion(
        stdout="".join(collector.stdout),
        stderr="".join(collector.stderr),
        returncode=process.returncode,
        status=status,
        started_utc=started_utc,
        finished_utc=utc_stamp(),
        elapsed_ms=int((time.monotonic() - start) * 1000),
        ttft_ms=collector.ttft_ms,
    )


def write_run_config(
    template_dir: Path,
    agent_dir: Path,
    base_url: str,
    model: str,
    max_tokens: int,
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
    provider["models"][0]["maxTokens"] = max_tokens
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


def git_modified_paths(workspace: Path) -> tuple[str, ...]:
    """Return sorted relative paths changed in a workspace git repo."""
    if not (workspace / ".git").exists():
        return ()
    try:
        result = subprocess.run(
            ["git", "-C", str(workspace), "status", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=GIT_STATUS_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ()
    if result.returncode != 0:
        return ()
    paths = {line[3:].split(" -> ", 1)[-1] for line in result.stdout.splitlines()}
    return tuple(sorted(paths))


def check_args(args: argparse.Namespace) -> str | None:
    """Return a validation message when one supervisor argument is invalid."""
    if args.limit < 1:
        return "--limit must be a positive integer"
    if args.max_tokens < 1:
        return "--max-tokens must be a positive integer"
    if args.timeout < 0:
        return "--timeout must be zero or greater"
    if args.max_turns < 0:
        return "--max-turns must be zero or greater"
    if args.workspace is not None and not args.workspace.resolve().is_dir():
        return "--workspace must be an existing directory"
    return None


def run(args: argparse.Namespace, template_dir: Path) -> int:
    """Dispatch one task and persist evidence only after secret validation."""
    problem = check_args(args)
    if problem is not None:
        print(problem)
        return 2
    workspace = args.workspace.resolve() if args.workspace is not None else None
    prompt = extract_candidate_prompt(args.task.read_text(encoding="utf-8"))
    prompt, attached_assets = attach_linked_assets(prompt, args.task.parent)
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    secret_value = os.environ.get(PI_ENV_NAME)
    with tempfile.TemporaryDirectory(prefix="pi-run-") as temp:
        agent_dir = Path(temp) / "agent"
        cwd = workspace if workspace is not None else Path(temp) / "workspace"
        if workspace is None:
            cwd.mkdir(parents=True, exist_ok=True)
        checked = write_run_config(
            template_dir,
            agent_dir,
            args.base_url,
            args.model,
            args.max_tokens,
            secret_value,
        )
        if not checked.ok:
            for problem in checked.problems:
                print(problem)
            return 2
        argv = build_argv(agent_dir, args.model, prompt, tools=args.tools)
        env = build_child_env()
        completion = dispatch(
            argv,
            env,
            cwd,
            timeout=args.timeout,
            max_turns=args.max_turns,
        )
        modified = git_modified_paths(cwd)
        if secret_in_streams(
            completion.stdout,
            completion.stderr,
            secret_value=secret_value,
        ):
            print("resolved secret in captured streams; no evidence written")
            return 3
        events, dropped = select_json_events(completion.stdout, args.limit)
        metrics = summarize_events(events)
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
            max_tokens=args.max_tokens,
            status=completion.status,
            returncode=completion.returncode,
            stdout_events=len(events),
            stdout_dropped=dropped,
            stderr_lines=len(completion.stderr.splitlines()),
            started_utc=completion.started_utc,
            finished_utc=completion.finished_utc,
            elapsed_ms=completion.elapsed_ms,
            ttft_ms=completion.ttft_ms,
            turns=metrics.turns,
            duration_ms=metrics.duration_ms,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
            reasoning_tokens=metrics.reasoning_tokens,
            cache_read_tokens=metrics.cache_read_tokens,
            cache_write_tokens=metrics.cache_write_tokens,
            total_tokens=metrics.total_tokens,
            cost_usd=metrics.cost_usd,
            tool_calls=metrics.tool_calls,
            tool_errors=metrics.tool_errors,
            output_tok_per_s=metrics.output_tok_per_s,
            stop_reason=metrics.stop_reason,
            served_model=metrics.served_model,
            attached_assets=attached_assets,
            tools=args.tools,
            max_turns=args.max_turns,
            files_modified=modified,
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
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--tools", default=DEFAULT_TOOLS)
    parser.add_argument("--workspace", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=0)
    parser.add_argument("--max-turns", type=int, default=0)
    args = parser.parse_args(argv)
    template_dir = Path(__file__).resolve().parent / "agent"
    try:
        return run(args, template_dir)
    except (OSError, ValueError) as exc:
        print(f"pi launch cannot run: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
