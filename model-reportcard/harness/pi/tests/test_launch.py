"""Tests for the Pi launch supervisor with subprocess mocked."""

import json
import os
import shlex
import signal
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from launch import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TOOLS,
    NO_TOOLS_FLAGS,
    PI_ENV_NAME,
    PI_FLAGS,
    POLL_SECONDS,
    SANDBOX_AGENT_DIR,
    SANDBOX_ROOT,
    SYSTEM_PROMPT,
    TOOL_SYSTEM_PROMPT,
    Completion,
    attach_linked_assets,
    build_argv,
    build_child_env,
    create_attempt_dir,
    dispatch,
    extract_candidate_prompt,
    find_bubblewrap,
    fleet_guard_error,
    run,
    sandbox_command,
    sandbox_env,
    secret_in_streams,
    select_json_events,
    summarize_events,
)

MIN_SECRET_REDACTIONS = 3

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "agent"
SAMPLE_VALUE = "sk-live-abcdefghijklmnop"
TASK = (
    "# Sample task\n\nPreamble stays out.\n\n"
    "Dimension: one-off\n"
    "## Candidate\n\nFirst line.\n\nSecond line.\n\n"
    "## Grading\n\n1. First check.\n\n"
    "## Notes\n\nA note stays out.\n"
)
SUPPRESSION_FLAGS = ("--no-context-files", "--no-prompt-templates")


def arguments(
    out: Path,
    task: Path,
    limit: int = 5,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    tools: str = DEFAULT_TOOLS,
    workspace: Path | None = None,
    timeout: int = 0,
    max_turns: int = 0,
) -> SimpleNamespace:
    """Return the parsed-argument shape the supervisor expects."""
    return SimpleNamespace(
        task=task,
        out=out,
        base_url="https://inference.example.invalid/v1",
        model="student-model",
        limit=limit,
        max_tokens=max_tokens,
        tools=tools,
        workspace=workspace,
        timeout=timeout,
        max_turns=max_turns,
        readonly_glob=[],
    )


class FakeProcess:
    """A Popen stand-in with prefilled streams and a scripted wait."""

    def __init__(
        self,
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
        timeout_calls: int = 0,
    ) -> None:
        """Store the streams and the number of waits that time out."""
        self.stdout = iter(stdout.splitlines(keepends=True))
        self.stderr = iter(stderr.splitlines(keepends=True))
        self.returncode: int | None = None
        self.final_code = returncode
        self.timeout_calls = timeout_calls
        self.wait_calls = 0
        self.wait_timeouts: list[float | None] = []
        self.killed = False
        self.terminated = False

    def wait(self, timeout: float | None = None) -> int:
        """Return the final code, or raise while the scripted calls last."""
        self.wait_calls += 1
        self.wait_timeouts.append(timeout)
        if self.wait_calls <= self.timeout_calls and not self.killed:
            command = "pi"
            raise subprocess.TimeoutExpired(command, timeout or 0)
        self.returncode = -9 if self.killed else self.final_code
        return self.returncode

    def terminate(self) -> None:
        """Mark the process as politely stopped."""
        self.terminated = True

    def kill(self) -> None:
        """Mark the process as killed and set its final code."""
        self.killed = True
        self.returncode = -9


class ArgvTest(unittest.TestCase):
    """The launch argv carries only the documented controls."""

    def test_build_argv_contract(self) -> None:
        """The argv holds the closed flag set, the provider, model and prompt."""
        agent_dir = Path("agent-dir")
        prompt = "Do the work."
        argv = build_argv(agent_dir, "student-model", prompt)
        self.assertEqual(
            argv,
            [
                "pi",
                *PI_FLAGS,
                *NO_TOOLS_FLAGS,
                "--system-prompt",
                SYSTEM_PROMPT,
                "--provider",
                "student",
                "--model",
                "student-model",
                "--agent-dir",
                str(agent_dir),
                "--",
                prompt,
            ],
        )

    def test_build_argv_tool_modes(self) -> None:
        """Text-only mode suppresses tools; tool mode sends an allowlist."""
        plain = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        for flag in NO_TOOLS_FLAGS:
            self.assertIn(flag, plain)
        self.assertNotIn("--tools", plain)
        self.assertEqual(plain[plain.index("--system-prompt") + 1], SYSTEM_PROMPT)
        tooled = build_argv(
            Path("agent-dir"),
            "student-model",
            "Do the work.",
            tools="read,write,edit,bash",
        )
        for flag in NO_TOOLS_FLAGS:
            self.assertNotIn(flag, tooled)
        self.assertEqual(tooled[tooled.index("--tools") + 1], "read,write,edit,bash")
        self.assertEqual(
            tooled[tooled.index("--system-prompt") + 1],
            TOOL_SYSTEM_PROMPT,
        )
        for flag in PI_FLAGS:
            self.assertIn(flag, tooled)
        self.assertNotIn("--no-mcp", tooled)
        self.assertIn("--no-mcp", build_argv(Path("agent-dir"), "student-model", "Do the work.", tools="read", no_mcp=True))
        self.assertEqual(sandbox_env({"PATH": "/bin"}, lean_spec=True)["LEAN_STACK_SIZE_KB"], "131072")

    def test_no_session_directory_flag(self) -> None:
        """No session-dir flag appears anywhere in the argv."""
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        self.assertNotIn("--session-dir", argv)

    def test_suppression_flags_present(self) -> None:
        """Context files, MCP servers and prompt templates stay off."""
        for flag in SUPPRESSION_FLAGS:
            self.assertIn(flag, PI_FLAGS)
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        for flag in SUPPRESSION_FLAGS:
            self.assertIn(flag, argv)

    def test_system_prompt_precedes_provider(self) -> None:
        """The neutral system prompt appears once, before the provider."""
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        self.assertEqual(argv.count("--system-prompt"), 1)
        self.assertLess(argv.index("--system-prompt"), argv.index("--provider"))
        self.assertEqual(argv[argv.index("--system-prompt") + 1], SYSTEM_PROMPT)

    def test_build_child_env_uses_names_only_at_the_boundary(self) -> None:
        """The child environment holds values, while the caller records names."""
        env = build_child_env(
            {
                "PATH": "/bin",
                "HOME": "/home/pi",
                PI_ENV_NAME: SAMPLE_VALUE,
                "OTHER": "x",
            },
        )
        self.assertEqual(sorted(env), sorted(["PATH", "HOME", PI_ENV_NAME]))
        self.assertNotIn("OTHER", env)


class PromptTest(unittest.TestCase):
    """Only the Candidate body and contained assets become the prompt."""

    def test_extract_candidate_only(self) -> None:
        """Preamble, Grading and later sections stay out."""
        prompt = extract_candidate_prompt(TASK)
        self.assertEqual(prompt, "First line.\n\nSecond line.")
        self.assertNotIn("Preamble", prompt)
        self.assertNotIn("Grading", prompt)

    def test_extract_preserves_candidate_subsections(self) -> None:
        """Architect briefs and repair feedback remain in the dispatched prompt."""
        task = (
            "# Sample task\n\n## Candidate\n\nBase request.\n\n"
            "## Architect Brief\n\nKeep the brief.\n\n"
            "## Repair Iteration 2/3\n\nFix the failed check.\n\n"
            "## Grading\n\nCheck.\n"
        )
        prompt = extract_candidate_prompt(task)
        self.assertIn("Base request.", prompt)
        self.assertIn("## Architect Brief", prompt)
        self.assertIn("Keep the brief.", prompt)
        self.assertIn("## Repair Iteration 2/3", prompt)
        self.assertIn("Fix the failed check.", prompt)
        self.assertNotIn("## Grading", prompt)

    def test_extract_missing_heading_raises(self) -> None:
        """A task without Candidate fails with a named error."""
        with self.assertRaises(ValueError):
            extract_candidate_prompt("# Sample\n\nNo candidate here.\n")

    def test_select_json_events_drops_noise_and_honours_cap(self) -> None:
        """Only JSON objects pass, and the cap limits the evidence size."""
        events, dropped = select_json_events('{"a": 1}\nnoise\n{"b": 2}\n{"c": 3}\n', 2)
        self.assertEqual(len(events), 2)
        self.assertEqual(dropped, 2)

    def test_secret_in_streams_finds_value(self) -> None:
        """A resolved value in either stream is found."""
        self.assertTrue(
            secret_in_streams("ok", f"error {SAMPLE_VALUE}", secret_value=SAMPLE_VALUE),
        )
        self.assertFalse(secret_in_streams("ok", "error", secret_value=SAMPLE_VALUE))

    def test_attach_linked_assets_appends_in_first_appearance_order(self) -> None:
        """Each linked asset appears once, in first-appearance order."""
        with tempfile.TemporaryDirectory() as temp:
            task_dir = Path(temp)
            assets = task_dir / "assets"
            assets.mkdir()
            (assets / "one.md").write_text("One body.\n", encoding="utf-8")
            (assets / "two.md").write_text("Two body.\n", encoding="utf-8")
            prompt = "Read [one](assets/one.md) then [two](assets/two.md)."
            prompt += " See [one again](assets/one.md)."
            augmented, attached = attach_linked_assets(prompt, task_dir)
        self.assertEqual(attached, ("assets/one.md", "assets/two.md"))
        self.assertIn("\n\n---\n### Attachment: assets/one.md\n\nOne body.", augmented)
        self.assertLess(
            augmented.index("Attachment: assets/one.md"),
            augmented.index("Attachment: assets/two.md"),
        )
        self.assertEqual(augmented.count("Attachment: assets/one.md"), 1)

    def test_attach_linked_assets_rejects_traversal(self) -> None:
        """A link that resolves outside assets fails before dispatch."""
        with tempfile.TemporaryDirectory() as temp:
            task_dir = Path(temp)
            (task_dir / "assets").mkdir()
            with self.assertRaises(ValueError):
                attach_linked_assets("Read [x](assets/../../secret.md).", task_dir)

    def test_attach_linked_assets_rejects_symlink(self) -> None:
        """A symlinked asset fails the regular-file check."""
        with tempfile.TemporaryDirectory() as temp:
            task_dir = Path(temp)
            assets = task_dir / "assets"
            assets.mkdir()
            (assets / "real.md").write_text("Real.\n", encoding="utf-8")
            (assets / "link.md").symlink_to(assets / "real.md")
            with self.assertRaises(ValueError):
                attach_linked_assets("Read [x](assets/link.md).", task_dir)


class MetricsTest(unittest.TestCase):
    """Delivery telemetry rolls up from turn_end events."""

    def test_summarize_events_sums_turns(self) -> None:
        """Token counts, duration and last-turn labels come from turn events."""

        def turn(
            duration: int,
            output: int,
            reason: str,
            model: str,
        ) -> dict[str, object]:
            """Return one turn_end event with the given delivery values."""
            return {
                "type": "turn_end",
                "message": {
                    "durationMs": duration,
                    "model": model,
                    "stopReason": reason,
                    "usage": {
                        "input": 10,
                        "output": output,
                        "reasoning": 2,
                        "cacheRead": 1,
                        "cacheWrite": 3,
                        "totalTokens": 100,
                    },
                },
            }

        events: list[dict[str, object]] = [
            {"type": "message_update"},
            turn(1000, 50, "length", "first-model"),
            turn(3000, 150, "stop", "last-model"),
        ]
        metrics = summarize_events(events)
        self.assertEqual(metrics.turns, 2)
        self.assertEqual(metrics.duration_ms, 4000)
        self.assertEqual(metrics.input_tokens, 20)
        self.assertEqual(metrics.output_tokens, 200)
        self.assertEqual(metrics.reasoning_tokens, 4)
        self.assertEqual(metrics.cache_read_tokens, 2)
        self.assertEqual(metrics.cache_write_tokens, 6)
        self.assertEqual(metrics.total_tokens, 200)
        self.assertEqual(metrics.output_tok_per_s, 50.0)
        self.assertEqual(metrics.stop_reason, "stop")
        self.assertEqual(metrics.served_model, "last-model")

    def test_summarize_events_without_turns(self) -> None:
        """No turn_end event yields zero counts and no rate."""
        metrics = summarize_events([{"type": "message_update"}])
        self.assertEqual(metrics.turns, 0)
        self.assertEqual(metrics.cost_usd, 0.0)
        self.assertEqual(metrics.tool_calls, 0)
        self.assertEqual(metrics.tool_errors, 0)
        self.assertIsNone(metrics.output_tok_per_s)
        self.assertIsNone(metrics.stop_reason)
        self.assertIsNone(metrics.served_model)

    def test_summarize_events_costs_and_tool_activity(self) -> None:
        """Cost, tool calls and tool errors sum across turn events."""
        events: list[dict[str, object]] = [
            {
                "type": "turn_end",
                "message": {
                    "content": [
                        {"type": "toolCall"},
                        {"type": "toolCall"},
                        {"type": "text"},
                    ],
                    "usage": {"cost": {"total": 0.0123456}},
                },
                "toolResults": [{"isError": True}, {"isError": False}],
            },
            {
                "type": "turn_end",
                "message": {
                    "content": [{"type": "toolCall"}],
                    "usage": {"cost": {"total": 0.0000004}},
                },
                "toolResults": [{"isError": True}],
            },
        ]
        metrics = summarize_events(events)
        self.assertEqual(metrics.cost_usd, 0.012346)
        self.assertEqual(metrics.tool_calls, 3)
        self.assertEqual(metrics.tool_errors, 2)


class DispatchTest(unittest.TestCase):
    """The supervisor streams Pi through Popen and records delivery telemetry."""

    def test_dispatch_uses_popen_without_shell(self) -> None:
        """Popen takes an argument list, pipes, UTF-8 text and the given cwd."""
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        fake = FakeProcess('{"type": "turn_end"}\n', "warn\n")
        with patch("launch.subprocess.Popen", return_value=fake) as mocked:
            completion = dispatch(argv, {"PATH": "/bin"}, Path("workspace"))
        mocked.assert_called_once()
        self.assertEqual(mocked.call_args.args[0], argv)
        self.assertEqual(mocked.call_args.kwargs["cwd"], "workspace")
        self.assertTrue(mocked.call_args.kwargs["text"])
        self.assertTrue(mocked.call_args.kwargs["start_new_session"])
        self.assertEqual(mocked.call_args.kwargs["encoding"], "utf-8")
        self.assertNotIn("shell", mocked.call_args.kwargs)
        self.assertEqual(fake.wait_timeouts, [POLL_SECONDS])
        self.assertEqual(completion.status, "completed")
        self.assertEqual(completion.stdout, '{"type": "turn_end"}\n')
        self.assertEqual(completion.stderr, "warn\n")
        self.assertEqual(completion.returncode, 0)
        self.assertTrue(completion.started_utc.endswith("Z"))
        self.assertTrue(completion.finished_utc.endswith("Z"))
        self.assertGreaterEqual(completion.elapsed_ms, 0)
        self.assertIsNotNone(completion.ttft_ms)

    def test_dispatch_sets_ttft_from_first_telemetry_line(self) -> None:
        """Noise and non-delivery events do not start the delivery clock."""
        stdout = '{"type": "message_start"}\nnoise\n{"type": "message_update"}\n'
        fake = FakeProcess(stdout)
        with patch("launch.subprocess.Popen", return_value=fake):
            completion = dispatch(["pi"], {}, Path("workspace"))
        self.assertIsNotNone(completion.ttft_ms)
        self.assertGreaterEqual(completion.ttft_ms or 0, 0)

    def test_dispatch_without_telemetry_has_no_ttft(self) -> None:
        """A stream with no delivery event leaves TTFT unset."""
        fake = FakeProcess('{"type": "message_start"}\n')
        with patch("launch.subprocess.Popen", return_value=fake):
            completion = dispatch(["pi"], {}, Path("workspace"))
        self.assertIsNone(completion.ttft_ms)

    def test_dispatch_kills_process_at_deadline(self) -> None:
        """A positive deadline kill yields the timeout status and no shell."""
        fake = FakeProcess('{"type": "message_end"}\n', timeout_calls=20)
        with patch("launch.subprocess.Popen", return_value=fake) as mocked:
            completion = dispatch(["pi"], {}, Path("workspace"), timeout=1)
        self.assertEqual(completion.status, "launch-timeout")
        self.assertTrue(fake.killed)
        self.assertNotIn("shell", mocked.call_args.kwargs)

    def test_dispatch_zero_timeout_has_no_deadline(self) -> None:
        """A zero timeout polls a slow child without killing it."""
        fake = FakeProcess('{"type": "message_update"}\n', timeout_calls=3)
        with patch("launch.subprocess.Popen", return_value=fake):
            completion = dispatch(["pi"], {}, Path("workspace"), timeout=0)
        self.assertEqual(completion.status, "completed")
        self.assertFalse(fake.killed)
        self.assertGreaterEqual(fake.wait_calls, 4)
        self.assertEqual(set(fake.wait_timeouts), {POLL_SECONDS})

    def test_dispatch_enforces_max_turns_live(self) -> None:
        """The second turn_end stops the child and keeps captured streams."""
        turns = "".join('{"type": "turn_end"}\n' for _ in range(3))
        fake = FakeProcess(f'{{"type": "message_update"}}\n{turns}', "warn\n")
        with patch("launch.subprocess.Popen", return_value=fake) as mocked:
            completion = dispatch(["pi"], {}, Path("workspace"), max_turns=2)
        self.assertEqual(completion.status, "turn-limit")
        self.assertTrue(fake.terminated)
        self.assertFalse(fake.killed)
        self.assertEqual(completion.stdout.count('"type": "turn_end"'), 2)
        self.assertEqual(completion.stderr, "warn\n")
        self.assertNotIn("shell", mocked.call_args.kwargs)

    def test_dispatch_reports_launch_failure(self) -> None:
        """An OSError from Popen becomes a status without streams."""
        with patch("launch.subprocess.Popen", side_effect=OSError("missing")):
            completion = dispatch(["pi"], {}, Path("workspace"))
        self.assertEqual(completion.status, "launch-failed")
        self.assertEqual(completion.stdout, "")
        self.assertTrue(completion.finished_utc.endswith("Z"))

    def test_dispatch_kills_process_group_at_deadline(self) -> None:
        """A timed-out child group is signalled, including its tool processes."""
        fake = FakeProcess('{"type": "message_end"}\n', timeout_calls=20)
        fake.pid = 4242

        def kill_group(_pid: int, sig: int) -> None:
            if sig == signal.SIGKILL:
                fake.killed = True
                fake.returncode = -9
            else:
                fake.terminated = True

        with (
            patch("launch.subprocess.Popen", return_value=fake),
            patch("launch.os.killpg", side_effect=kill_group) as mocked_kill,
        ):
            completion = dispatch(["pi"], {}, Path("workspace"), timeout=1)
        mocked_kill.assert_called_once_with(4242, signal.SIGKILL)
        self.assertEqual(completion.status, "launch-timeout")
        self.assertTrue(fake.killed)


class RunTest(unittest.TestCase):
    """The supervisor persists sanitized evidence only after validation."""

    def test_run_writes_private_evidence_with_names_only(self) -> None:
        """Both evidence files are owner-only and carry no secret value."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            done = Completion('{"type": "ok"}\nnoise\n', "warn\n", 0, "completed")
            with (
                patch.dict("launch.os.environ", {PI_ENV_NAME: SAMPLE_VALUE}),
                patch("launch.dispatch", return_value=done),
            ):
                code = run(arguments(out, task), TEMPLATE_DIR)
            evidence = (out / "evidence.jsonl").read_text(encoding="utf-8")
            metadata_text = (out / "metadata.json").read_text(encoding="utf-8")
            metadata = json.loads(metadata_text)
            modes = {
                path.name: stat.S_IMODE(path.stat().st_mode)
                for path in (out / "evidence.jsonl", out / "metadata.json")
            }
        self.assertEqual(code, 0)
        self.assertEqual(evidence, '{"type": "ok"}\n')
        self.assertIn(PI_ENV_NAME, metadata["env_names"])
        self.assertNotIn(SAMPLE_VALUE, metadata_text)
        self.assertEqual(modes, {"evidence.jsonl": 0o600, "metadata.json": 0o600})

    def test_run_records_telemetry_and_temp_workspace_cwd(self) -> None:
        """Metadata carries delivery fields and Pi runs inside a temp workspace."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            assets = root / "assets"
            assets.mkdir()
            (assets / "code-pack.md").write_text("Inline code.\n", encoding="utf-8")
            task.write_text(
                "# Sample task\n\n## Candidate\n\nUse [the pack](assets/code-pack.md).\n"
                "## Grading\n\nCheck.\n",
                encoding="utf-8",
            )
            out = root / "out"
            turn = json.dumps(
                {
                    "type": "turn_end",
                    "message": {
                        "durationMs": 2000,
                        "model": "student-model",
                        "stopReason": "stop",
                        "usage": {
                            "input": 10,
                            "output": 20,
                            "reasoning": 3,
                            "cacheRead": 1,
                            "cacheWrite": 2,
                            "totalTokens": 30,
                        },
                    },
                },
            )
            done = Completion(
                f'{{"type": "ok"}}\n{turn}\n',
                "warn\n",
                0,
                "completed",
                started_utc="2026-12-19T00:00:00Z",
                finished_utc="2026-12-19T00:00:01Z",
                elapsed_ms=1000,
                ttft_ms=12,
            )
            seen: list[tuple[list[str], Path]] = []

            def fake_dispatch(
                argv: list[str],
                env: dict[str, str],
                cwd: Path,
                timeout: int = 0,
                max_turns: int = 0,
            ) -> Completion:
                """Capture the argv and cwd, then return the stub completion."""
                self.assertIn(PI_ENV_NAME, env)
                self.assertEqual((timeout, max_turns), (0, 0))
                seen.append((argv, cwd))
                return done

            with (
                patch.dict("launch.os.environ", {PI_ENV_NAME: SAMPLE_VALUE}),
                patch("launch.dispatch", side_effect=fake_dispatch),
            ):
                code = run(arguments(out, task, max_tokens=9000), TEMPLATE_DIR)
            metadata = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
            argv, cwd = seen[0]
        self.assertEqual(code, 0)
        self.assertEqual(cwd.name, "workspace")
        self.assertNotEqual(cwd.parent, out)
        self.assertEqual(metadata["max_tokens"], 9000)
        self.assertEqual(metadata["attached_assets"], ["assets/code-pack.md"])
        self.assertEqual(metadata["started_utc"], "2026-12-19T00:00:00Z")
        self.assertEqual(metadata["finished_utc"], "2026-12-19T00:00:01Z")
        self.assertEqual(metadata["elapsed_ms"], 1000)
        self.assertEqual(metadata["ttft_ms"], 12)
        self.assertEqual(metadata["turns"], 1)
        self.assertEqual(metadata["duration_ms"], 2000)
        self.assertEqual(metadata["output_tokens"], 20)
        self.assertEqual(metadata["output_tok_per_s"], 10.0)
        self.assertEqual(metadata["stop_reason"], "stop")
        self.assertEqual(metadata["served_model"], "student-model")
        self.assertIn("### Attachment: assets/code-pack.md", argv[-1])
        self.assertIn(SYSTEM_PROMPT, argv)

    def test_run_records_workspace_changes_and_tool_mode(self) -> None:
        """A workspace git repo yields sorted paths and tool settings."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            workspace = root / "workspace"
            workspace.mkdir()
            subprocess.run(["git", "init", "-q", str(workspace)], check=True)
            (workspace / "b.txt").write_text("b\n", encoding="utf-8")
            (workspace / "a.txt").write_text("a\n", encoding="utf-8")
            out = root / "out"
            done = Completion('{"type": "ok"}\n', "", 0, "completed")
            seen: list[Path] = []

            def fake_dispatch(
                argv: list[str],
                _env: dict[str, str],
                cwd: Path,
                timeout: int = 0,
                max_turns: int = 0,
            ) -> Completion:
                """Capture the workspace cwd and return the stub completion."""
                self.assertEqual((timeout, max_turns), (0, 7))
                self.assertEqual(argv[argv.index("--tools") + 1], "read,bash")
                seen.append(cwd)
                return done

            args = arguments(
                out,
                task,
                tools="read,bash",
                workspace=workspace,
                max_turns=7,
            )
            with patch("launch.dispatch", side_effect=fake_dispatch):
                code = run(args, TEMPLATE_DIR)
            metadata = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(seen, [workspace.resolve()])
        self.assertEqual(metadata["files_modified"], ["a.txt", "b.txt"])
        self.assertEqual(metadata["tools"], "read,bash")
        self.assertEqual(metadata["max_turns"], 7)
        self.assertEqual(metadata["timeout"], 0)

    def test_run_rejects_missing_workspace(self) -> None:
        """A workspace path that is not a directory stops before dispatch."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            with patch("launch.dispatch") as mocked:
                code = run(
                    arguments(out, task, workspace=root / "absent"),
                    TEMPLATE_DIR,
                )
                mocked.assert_not_called()
        self.assertEqual(code, 2)

    def test_run_refuses_to_write_on_secret_in_stream(self) -> None:
        """Secrets are redacted; occupied out or post-redaction secret fails closed."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            tok, esc = 'sk-"q"\\s', json.dumps('sk-"q"\\s')[1:-1]
            done = Completion(json.dumps({"type": "ok", "nested": {"k": esc, "raw": tok}}) + "\n", f"error {tok}", 0, "completed")
            with patch.dict("launch.os.environ", {PI_ENV_NAME: tok}), patch("launch.dispatch", return_value=done):
                code = run(arguments(out, task), TEMPLATE_DIR)
            md, ev = json.loads((out / "metadata.json").read_text(encoding="utf-8")), (out / "evidence.jsonl").read_text(encoding="utf-8")
            self.assertEqual((secret_in_streams(f"x {esc}", secret_value=tok), code, md["model"], md["secret_redactions"] >= MIN_SECRET_REDACTIONS, tok in ev, esc in ev), (True, 0, "student-model", True, False, False))
            with patch("launch.dispatch") as mocked:
                self.assertEqual((run(arguments(out, task), TEMPLATE_DIR), mocked.called), (2, False))
            with patch.dict("launch.os.environ", {PI_ENV_NAME: tok}), patch("launch.dispatch", return_value=done), patch("launch.secret_in_streams", return_value=True):
                self.assertEqual((run(arguments(root / "out2", task), TEMPLATE_DIR), tuple((root / "out2").iterdir())), (3, ()))

    def test_run_rejects_non_positive_max_tokens(self) -> None:
        """A max-tokens value below one stops before dispatch."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            with patch("launch.dispatch") as mocked:
                code = run(arguments(out, task, max_tokens=0), TEMPLATE_DIR)
                mocked.assert_not_called()
            written = tuple(out.iterdir()) if out.exists() else ()
        self.assertEqual(code, 2)
        self.assertEqual(written, ())


class FleetGuardTest(unittest.TestCase):
    """Radiance launches fail closed unless the target is resident and idle elsewhere."""

    class Response:
        status = 200

        def __init__(self, doc: dict[str, object]) -> None:
            self.body = json.dumps(doc).encode("utf-8")

        def read(self) -> bytes:
            return self.body

        def __enter__(self) -> "FleetGuardTest.Response":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def _guard(self, models: list[dict[str, object]]) -> str | None:
        with patch(
            "launch.urllib.request.urlopen",
            return_value=self.Response({"models": models}),
        ):
            return fleet_guard_error("https://radiance.invalid/v1", "target", "key")

    def test_resident_target_with_idle_others_is_allowed(self) -> None:
        self.assertIsNone(
            self._guard(
                [
                    {"id": "target", "state": "resident", "in_flight": 0},
                    {"id": "other", "state": "cold", "in_flight": 0, "waiting": 0},
                ],
            ),
        )

    def test_cold_target_is_rejected(self) -> None:
        error = self._guard([{"id": "target", "state": "cold", "in_flight": 0}])
        self.assertIn("not resident", error or "")

    def test_busy_other_model_is_rejected(self) -> None:
        error = self._guard(
            [
                {"id": "target", "state": "resident", "in_flight": 0},
                {"id": "other", "state": "resident", "in_flight": 1},
            ],
        )
        self.assertIn("other Radiance models are busy", error or "")

    def test_packed_sibling_may_be_busy_but_must_be_resident(self) -> None:
        with patch.dict(os.environ, {"BENCH_PACK_MODELS": "target,sibling"}):
            self.assertIsNone(
                self._guard(
                    [
                        {"id": "target", "state": "resident", "in_flight": 0},
                        {"id": "sibling", "state": "resident", "in_flight": 2},
                        {"id": "external", "state": "cold", "in_flight": 0},
                    ],
                ),
            )
            error = self._guard(
                [
                    {"id": "target", "state": "resident", "in_flight": 0},
                    {"id": "sibling", "state": "cold", "in_flight": 0},
                ],
            )
            self.assertIn("allowed pack model sibling is not resident", error or "")
            error = self._guard(
                [
                    {"id": "target", "state": "resident", "in_flight": 0},
                    {"id": "sibling", "state": "resident", "in_flight": 0},
                    {"id": "external", "state": "resident", "in_flight": 1},
                ],
            )
            self.assertIn("other Radiance models are busy", error or "")

    def test_fleet_guard_failure_stops_before_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            with (
                patch.dict(
                    "launch.os.environ",
                    {PI_ENV_NAME: SAMPLE_VALUE, "BENCH_FLEET_GUARD": "radiance"},
                ),
                patch(
                    "launch.fleet_guard_error",
                    return_value="target is cold",
                ) as guard,
                patch("launch.dispatch") as mocked,
            ):
                code = run(arguments(out, task), TEMPLATE_DIR)
                mocked.assert_not_called()
        self.assertEqual(code, 2)
        guard.assert_called_once()


class SandboxTest(unittest.TestCase):
    """Each attempt is isolated in a unique /tmp/model-reportcard directory."""

    def test_sandbox_command_hides_host_and_binds_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "workspace"
            workspace.mkdir()
            agent = root / "agent"
            agent.mkdir()
            attempt = create_attempt_dir()
            try:
                argv = sandbox_command(
                    ["pi", "--model", "m"],
                    workspace,
                    agent,
                    attempt,
                    "/bin/bwrap",
                )
                env = sandbox_env({"PATH": "/bin", "HOME": "/home/alice"})
            finally:
                attempt.rmdir()
        self.assertIn("--unshare-all", argv)
        self.assertIn("--share-net", argv)
        destination = f"{SANDBOX_ROOT}/{attempt.name}"
        binds = [
            (argv[index + 1], argv[index + 2])
            for index, value in enumerate(argv)
            if value == "--bind"
        ]
        self.assertIn((str(workspace), destination), binds)
        self.assertIn((str(agent), SANDBOX_AGENT_DIR), binds)
        self.assertEqual(SANDBOX_AGENT_DIR, "/pi-agent")
        self.assertIn(SANDBOX_AGENT_DIR, argv)
        home_index = argv.index("--tmpfs")
        self.assertEqual(argv[home_index + 1], "/home")
        self.assertNotIn("/home/alice/dev", " ".join(argv))
        self.assertNotIn("/home/alice/.config", " ".join(argv))
        self.assertNotIn("/home/alice/agent-artifacts", " ".join(argv))
        self.assertEqual(env["HOME"], "/home/candidate")
        self.assertEqual(env["XDG_RUNTIME_DIR"], "/home/candidate/.run")
        self.assertEqual(argv[-1], "m")

    def test_run_creates_and_deletes_attempt_dir(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            done = Completion('{"type": "ok"}\n', "", 0, "completed")
            seen: list[Path] = []

            def fake_dispatch(
                argv: list[str],
                _env: dict[str, str],
                _cwd: Path,
                timeout: int = 0,
                max_turns: int = 0,
            ) -> Completion:
                del timeout, max_turns
                destinations = [
                    argv[index + 2]
                    for index, value in enumerate(argv)
                    if value == "--bind" and argv[index + 1] == str(_cwd.resolve())
                ]
                self.assertEqual(len(destinations), 1)
                destination = destinations[0]
                seen.append(Path(destination))
                self.assertTrue(Path(destination).exists())
                self.assertEqual(
                    Path(destination).parent,
                    SANDBOX_ROOT,
                )
                return done

            with (
                patch.dict("launch.os.environ", {PI_ENV_NAME: SAMPLE_VALUE}),
                patch("launch.dispatch", side_effect=fake_dispatch),
            ):
                code = run(arguments(out, task), TEMPLATE_DIR)
            self.assertEqual(code, 0)
            self.assertEqual(len(seen), 1)
            self.assertFalse(seen[0].exists())

    def test_real_bubblewrap_hides_private_directories(self) -> None:
        """An actual sandbox cannot see the host home or private fixture paths."""
        bwrap = find_bubblewrap()
        if bwrap is None:
            self.skipTest("bubblewrap is unavailable")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "workspace"
            workspace.mkdir()
            (workspace / "marker.txt").write_text("visible\n", encoding="utf-8")
            agent = root / "agent"
            agent.mkdir()
            attempt = create_attempt_dir()
            try:
                argv = sandbox_command(
                    [
                        "/run/current-system/sw/bin/bash",
                        "-lc",
                        (
                            f"test ! -e {shlex.quote(str(Path.home()))} && test ! -e "
                            f"{shlex.quote(str(root))} && cat marker.txt"
                        ),
                    ],
                    workspace,
                    agent,
                    attempt,
                    bwrap,
                )
                result = subprocess.run(
                    argv,
                    env=sandbox_env(
                        {"PATH": "/run/current-system/sw/bin", "PI_API_KEY": "x"},
                    ),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
            finally:
                attempt.rmdir()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "visible")

    def test_bubblewrap_readonly_glob_denies_protected_writes(self) -> None:
        bwrap = find_bubblewrap()
        if bwrap is None:
            self.skipTest("bubblewrap is unavailable")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "workspace"
            workspace.mkdir()
            protected = workspace / "sub"
            protected.mkdir()
            target = protected / "build.lockfile"
            target.write_text("original\n", encoding="utf-8")
            agent = root / "agent"
            agent.mkdir()
            attempt = create_attempt_dir()
            try:
                argv = sandbox_command(
                    [
                        "/run/current-system/sw/bin/bash",
                        "-c",
                        "echo changed > sub/build.lockfile",
                    ],
                    workspace,
                    agent,
                    attempt,
                    bwrap,
                    ("*.lockfile",),
                )
                result = subprocess.run(
                    argv,
                    env=sandbox_env({"PATH": "/run/current-system/sw/bin"}),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                original = target.read_text(encoding="utf-8")
            finally:
                attempt.rmdir()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(original, "original\n")

    def test_dispatch_timeout_kills_descendant_tool_processes(self) -> None:
        """An actual descendant process does not survive a timed-out attempt."""
        with tempfile.TemporaryDirectory() as temp:
            result = dispatch(
                [
                    "/run/current-system/sw/bin/bash",
                    "-c",
                    "sleep 30 & echo $!; wait",
                ],
                {"PATH": "/run/current-system/sw/bin"},
                Path(temp),
                timeout=1,
            )
            child_pid = int(result.stdout.strip().splitlines()[0])
            alive = True
            for _ in range(20):
                if not Path(f"/proc/{child_pid}").exists():
                    alive = False
                    break
                time.sleep(0.1)
        self.assertEqual(result.status, "launch-timeout")
        self.assertFalse(alive, "descendant process survived timeout cleanup")


if __name__ == "__main__":
    unittest.main()
