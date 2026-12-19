"""Tests for the Pi launch supervisor with subprocess mocked."""

import json
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from launch import (
    DISPATCH_TIMEOUT_SECONDS,
    PI_ENV_NAME,
    PI_FLAGS,
    Completion,
    build_argv,
    build_child_env,
    dispatch,
    extract_candidate_prompt,
    run,
    secret_in_streams,
    select_json_events,
)

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "agent"
SAMPLE_VALUE = "sk-live-abcdefghijklmnop"
TASK = (
    "# Sample task\n\nPreamble stays out.\n\n"
    "Dimension: one-off\n"
    "## Candidate\n\nFirst line.\n\nSecond line.\n\n"
    "## Grading\n\n1. First check.\n\n"
    "## Notes\n\nA note stays out.\n"
)


def arguments(out: Path, task: Path, limit: int = 5) -> SimpleNamespace:
    """Return the parsed-argument shape the supervisor expects."""
    return SimpleNamespace(
        task=task,
        out=out,
        base_url="https://inference.example.invalid/v1",
        model="student-model",
        limit=limit,
    )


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

    def test_no_session_directory_flag(self) -> None:
        """No session-dir flag appears anywhere in the argv."""
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        self.assertNotIn("--session-dir", argv)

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
    """Only the Candidate body becomes the prompt."""

    def test_extract_candidate_only(self) -> None:
        """Preamble, Grading and later sections stay out."""
        prompt = extract_candidate_prompt(TASK)
        self.assertEqual(prompt, "First line.\n\nSecond line.")
        self.assertNotIn("Preamble", prompt)
        self.assertNotIn("Grading", prompt)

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


class DispatchTest(unittest.TestCase):
    """The supervisor calls subprocess with an argument list and a timeout."""

    def test_dispatch_uses_argument_list_and_timeout(self) -> None:
        """No shell is used and both streams are captured."""
        argv = build_argv(Path("agent-dir"), "student-model", "Do the work.")
        with patch("launch.subprocess.run") as mocked:
            mocked.return_value = subprocess.CompletedProcess(
                argv,
                0,
                '{"type": "ok"}\n',
                "",
            )
            completion = dispatch(argv, {"PATH": "/bin"}, Path("workspace"))
        mocked.assert_called_once()
        self.assertEqual(mocked.call_args.args[0], argv)
        self.assertTrue(mocked.call_args.kwargs["capture_output"])
        self.assertEqual(mocked.call_args.kwargs["timeout"], DISPATCH_TIMEOUT_SECONDS)
        self.assertNotIn("shell", mocked.call_args.kwargs)
        self.assertEqual(completion.status, "completed")

    def test_dispatch_reports_timeout_without_streams(self) -> None:
        """A timeout becomes a status with no captured text."""
        with patch(
            "launch.subprocess.run",
            side_effect=subprocess.TimeoutExpired("pi", 1),
        ):
            completion = dispatch(["pi"], {}, Path("workspace"))
        self.assertEqual(completion.status, "launch-timeout")
        self.assertEqual(completion.stdout, "")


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

    def test_run_refuses_to_write_on_secret_in_stream(self) -> None:
        """A secret in either captured stream stops all persistence."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task.md"
            task.write_text(TASK, encoding="utf-8")
            out = root / "out"
            done = Completion("ok", f"error {SAMPLE_VALUE}", 0, "completed")
            with (
                patch.dict("launch.os.environ", {PI_ENV_NAME: SAMPLE_VALUE}),
                patch("launch.dispatch", return_value=done),
            ):
                code = run(arguments(out, task), TEMPLATE_DIR)
            written = tuple(out.iterdir())
        self.assertEqual(code, 3)
        self.assertEqual(written, ())


if __name__ == "__main__":
    unittest.main()
