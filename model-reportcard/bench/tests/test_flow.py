"""Tests for flow composition accepted-result and finalization behavior."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import validate_results
from suites import flow, real_issues


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, errors="replace",
    ).strip()


def synthetic_scenario(root: Path, name: str) -> dict[str, Any]:
    """Create one synthetic task and return its flow scenario."""
    repo, over = root / "repo", root / "overlay"
    repo.mkdir()
    over.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "bench@example.invalid")
    git(repo, "config", "user.name", "bench")
    files = {
        "app.py": ("VALUE = 1\n", "VALUE = 2\n"),
        "test_app.py": (
            "from app import VALUE\nassert VALUE == 1\n",
            "from app import VALUE\nassert VALUE == 2\n",
        ),
    }
    for path, (before, after) in files.items():
        (repo / path).write_text(before)
        (over / path).write_text(after)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    task = {
        "source_repo": str(repo),
        "base_ref": git(repo, "rev-parse", "HEAD"),
        "truth_overlay": str(over),
        "hidden_paths": ["test_app.py"],
        "eval_cmd": "python3 test_app.py",
        "tools": "read,write,edit,bash",
        "max_turns": 0,
        "prompt": "Set VALUE to two.",
    }
    cfg = root / "real.json"
    cfg.write_text(json.dumps({"tasks": {"synthetic": task}}))
    return {"name": name, "real_config": str(cfg), "_real_config": str(cfg), "task": "synthetic"}


def flow_args(root: Path, *, iters: int = 3) -> SimpleNamespace:
    """Return deterministic arguments for one flow run."""
    return SimpleNamespace(out=root / "out", base_url="http://example.invalid", model="local-model", api_key_file=None,
                           cloud_model=None, cloud_base_url=None, cloud_api_key_file=None,
                           max_iters=iters, iter_timeout=900, dry_run=False)


def run_launch(
    root: Path,
    scenario: dict[str, Any],
    variant: dict[str, Any],
    launch: Callable[..., Any],
    name: str = "full",
) -> dict[str, Any]:
    with patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")}), patch.object(flow, "launch_stage", launch):
        return flow.run_flow(scenario, name, variant, flow_args(root))


def gate_evidence(out: Path, text: str, reason: str = "stop", prior: str = "") -> None:
    def event(body: str, why: str) -> dict[str, Any]:
        return {"type": "turn_end", "message": {"content": [{"type": "text", "text": body}], "stopReason": why}}
    events = ([event(prior, "length")] if prior else []) + [event(text, reason)]
    out.mkdir(parents=True, exist_ok=True)
    (out / "evidence.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


class FlowTests(unittest.TestCase):
    """A first-pass acceptance ends the loop and finalizes before cleanup."""

    def test_first_pass_breaks_and_records_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="flow-test-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            real_config = root / "real.json"
            real_config.write_text(
                json.dumps(
                    {
                        "tasks": {
                            "synthetic": {
                                "source_repo": str(repo),
                                "base_ref": base,
                                "truth_overlay": str(overlay),
                                "hidden_paths": ["test_app.py"],
                                "eval_cmd": "python3 test_app.py",
                                "tools": "read,write,edit,bash",
                                "max_turns": 0,
                                "prompt": "Set VALUE to two.",
                            },
                        },
                    },
                ),
                encoding="utf-8",
            )
            scenario = {
                "name": "synthetic-flow",
                "real_config": str(real_config),
                "_real_config": str(real_config),
                "task": "synthetic",
            }
            variant = {"max_iters": 3, "review_stages": [], "max_review_cycles": 0}

            def fake_launch(
                _name: str,
                _model: str,
                _url: str,
                _key: str | None,
                _prompt: str,
                _tools: str,
                ws: Path,
                _out: Path,
                _timeout: int,
                _max_turns: int = 0,
            ) -> tuple[int, str, dict[str, Any]]:
                (ws / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                return (
                    0,
                    "done",
                    {
                        "status": "completed",
                        "elapsed_ms": 5,
                        "turns": 1,
                        "cost_usd": 0.0,
                    },
                )

            args = SimpleNamespace(
                out=root / "out",
                base_url="http://example.invalid",
                model="test-model",
                api_key_file=None,
                cloud_model=None,
                cloud_base_url=None,
                cloud_api_key_file=None,
                max_iters=3,
                iter_timeout=900,
                dry_run=False,
            )
            with (
                patch.dict(
                    os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")},
                ),
                patch.object(flow, "launch_stage", fake_launch),
            ):
                result = flow.run_flow(scenario, "lean", variant, args)
        self.assertTrue(result["accepted"])
        self.assertTrue(result["pass_at_1"])
        self.assertTrue(result["pass_at_n"])
        self.assertEqual(result["iters"], 1)
        self.assertEqual(result["repair_cycles"], 0)
        self.assertEqual(result["review_cycles"], 0)
        self.assertIn("app.py", result["files_modified"])


    def test_full_first_pass_runs_all_gates_and_cloud_telemetry(self) -> None:
        with tempfile.TemporaryDirectory(prefix="flow-full-test-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            real_config = root / "real.json"
            real_config.write_text(
                json.dumps(
                    {
                        "tasks": {
                            "synthetic": {
                                "source_repo": str(repo),
                                "base_ref": base,
                                "truth_overlay": str(overlay),
                                "hidden_paths": ["test_app.py"],
                                "eval_cmd": "python3 test_app.py",
                                "tools": "read,write,edit,bash",
                                "max_turns": 0,
                                "prompt": "Set VALUE to two.",
                            },
                        },
                    },
                ),
                encoding="utf-8",
            )
            scenario = {
                "name": "synthetic-full",
                "real_config": str(real_config),
                "_real_config": str(real_config),
                "task": "synthetic",
            }
            variant = {
                "max_iters": 3,
                "brief": {
                    "name": "architect",
                    "prompt": "Brief the task.",
                    "tools": "read,grep,find,ls",
                    "slot": "cloud",
                },
                "review_stages": [
                    {
                        "name": "reviewer",
                        "prompt_template": "Review {diff} {failure_tail}",
                        "tools": "read,grep,find,ls",
                        "slot": "cloud",
                    },
                    {
                        "name": "documenter",
                        "prompt_template": "Document {diff} {previous_review}",
                        "tools": "read,write,edit,grep,find,ls",
                        "slot": "cloud",
                    },
                ],
                "max_review_cycles": 2,
            }
            calls = []
            implementer_prompts = []

            def fake_launch(
                name: str,
                _model: str,
                _url: str,
                _key: str | None,
                prompt: str,
                _tools: str,
                ws: Path,
                out: Path,
                _timeout: int,
                _max_turns: int = 0,
            ) -> tuple[int, str, dict[str, Any]]:
                calls.append(name)
                if name.startswith("implementer"):
                    implementer_prompts.append(prompt)
                    (ws / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                if name.startswith("documenter"):
                    (ws / "docs").mkdir(exist_ok=True)
                    (ws / "docs" / "note.md").write_text("docs\n", encoding="utf-8")
                md = {"status": "completed", "stop_reason": "stop", "elapsed_ms": 5, "turns": 1, "input_tokens": 6, "output_tokens": 4, "total_tokens": 10, "cost_usd": 0.01}
                gate_evidence(out, "stage output\nVERDICT: APPROVE")
                return 0, "stage output\nVERDICT: APPROVE", md

            args = SimpleNamespace(
                out=root / "out",
                base_url="http://example.invalid",
                model="local-model",
                api_key_file=None,
                cloud_model="cloud-model",
                cloud_base_url="http://cloud.invalid/v1",
                cloud_api_key_file=None,
                max_iters=3,
                iter_timeout=900,
                dry_run=False,
            )
            with (
                patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")}),
                patch.object(flow, "launch_stage", fake_launch),
            ):
                result = flow.run_flow(scenario, "full", variant, args)
        self.assertEqual(calls, ["architect", "implementer-1", "reviewer-1", "documenter-1"])
        self.assertTrue(result["accepted"])
        self.assertEqual(result["iters"], 1)
        self.assertEqual(result["review_cycles"], 1)
        self.assertEqual(result["cloud_stage_calls"], 3)
        self.assertEqual(result["cloud_review_cycles"], 1)
        self.assertEqual(result["cloud_review_stage_calls"], 2)
        self.assertAlmostEqual(result["cloud_cost_usd"], 0.03)
        self.assertIn("app.py", result["files_modified"])
        self.assertIn("docs/note.md", result["files_modified"])
        self.assertIn("## Architect Brief", implementer_prompts[0])
        self.assertIn("stage output", implementer_prompts[0])


    def test_timed_out_reviewer_blocks_delivery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="flow-timeout-test-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            real_config = root / "real.json"
            real_config.write_text(
                json.dumps(
                    {
                        "tasks": {
                            "synthetic": {
                                "source_repo": str(repo),
                                "base_ref": base,
                                "truth_overlay": str(overlay),
                                "hidden_paths": ["test_app.py"],
                                "eval_cmd": "python3 test_app.py",
                                "tools": "read,write,edit,bash",
                                "max_turns": 0,
                                "prompt": "Set VALUE to two.",
                            },
                        },
                    },
                ),
                encoding="utf-8",
            )
            scenario = {
                "name": "synthetic-timeout",
                "real_config": str(real_config),
                "_real_config": str(real_config),
                "task": "synthetic",
            }
            variant = {
                "max_iters": 2,
                "review_stages": [
                    {
                        "name": "reviewer",
                        "prompt_template": "Review {diff}",
                        "tools": "read,grep,find,ls",
                        "slot": "cloud",
                    },
                ],
                "max_review_cycles": 1,
            }

            def fake_launch(
                name: str,
                _model: str,
                _url: str,
                _key: str | None,
                _prompt: str,
                _tools: str,
                ws: Path,
                _out: Path,
                _timeout: int,
                _max_turns: int = 0,
            ) -> tuple[int, str, dict[str, Any]]:
                if name.startswith("implementer"):
                    (ws / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                    return 0, "done", {"status": "completed"}
                return 124, "", {"status": "launch-timeout"}

            args = SimpleNamespace(
                out=root / "out",
                base_url="http://example.invalid",
                model="local-model",
                api_key_file=None,
                cloud_model="cloud-model",
                cloud_base_url="http://cloud.invalid/v1",
                cloud_api_key_file=None,
                max_iters=2,
                iter_timeout=900,
                dry_run=False,
            )
            with (
                patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")}),
                patch.object(flow, "launch_stage", fake_launch),
            ):
                result = flow.run_flow(scenario, "full", variant, args)
        self.assertFalse(result["accepted"])
        self.assertTrue(result["infrastructure_failures"])
        self.assertEqual(result["infrastructure_failures"][0]["status"], "launch-timeout")

    def test_post_gate_failure_runs_repair_round(self) -> None:
        with tempfile.TemporaryDirectory(prefix="flow-repair-test-") as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            git(repo, "config", "user.email", "bench@example.invalid")
            git(repo, "config", "user.name", "bench")
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 1\n", encoding="utf-8",
            )
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            overlay = root / "overlay"
            overlay.mkdir()
            (overlay / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            (overlay / "test_app.py").write_text(
                "from app import VALUE\nassert VALUE == 2\n", encoding="utf-8",
            )
            real_config = root / "real.json"
            real_config.write_text(
                json.dumps(
                    {
                        "tasks": {
                            "synthetic": {
                                "source_repo": str(repo),
                                "base_ref": base,
                                "truth_overlay": str(overlay),
                                "hidden_paths": ["test_app.py"],
                                "eval_cmd": "python3 test_app.py",
                                "tools": "read,write,edit,bash",
                                "max_turns": 0,
                                "prompt": "Set VALUE to two.",
                            },
                        },
                    },
                ),
                encoding="utf-8",
            )
            scenario = {
                "name": "synthetic-repair",
                "real_config": str(real_config),
                "_real_config": str(real_config),
                "task": "synthetic",
            }
            variant = {
                "max_iters": 3,
                "review_stages": [
                    {
                        "name": "documenter",
                        "prompt_template": "Document {diff}",
                        "tools": "read,write,edit,grep,find,ls",
                        "slot": "cloud",
                    },
                ],
                "max_review_cycles": 2,
            }
            calls = []
            implementer_prompts = []

            def fake_launch(
                name: str,
                _model: str,
                _url: str,
                _key: str | None,
                prompt: str,
                _tools: str,
                ws: Path,
                _out: Path,
                _timeout: int,
                _max_turns: int = 0,
            ) -> tuple[int, str, dict[str, Any]]:
                calls.append(name)
                if name.startswith("implementer"):
                    implementer_prompts.append(prompt)
                    (ws / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
                elif name == "documenter-1":
                    (ws / "app.py").write_text("VALUE = 3\n", encoding="utf-8")
                elif name == "documenter-2":
                    (ws / "docs").mkdir(exist_ok=True)
                    (ws / "docs" / "note.md").write_text("docs\n", encoding="utf-8")
                return 0, "ok", {"status": "completed"}

            args = SimpleNamespace(
                out=root / "out",
                base_url="http://example.invalid",
                model="local-model",
                api_key_file=None,
                cloud_model="cloud-model",
                cloud_base_url="http://cloud.invalid/v1",
                cloud_api_key_file=None,
                max_iters=3,
                iter_timeout=900,
                dry_run=False,
            )
            with (
                patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")}),
                patch.object(flow, "launch_stage", fake_launch),
            ):
                result = flow.run_flow(scenario, "full", variant, args)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["iters"], 2)
        self.assertEqual(result["review_cycles"], 2)
        self.assertEqual(calls, ["implementer-1", "documenter-1", "implementer-2", "documenter-2"])
        self.assertIn("## Repair Iteration 2/3", implementer_prompts[1])
        self.assertIn("Previous failure feedback", implementer_prompts[1])

    def test_post_stage_integrity_failure_stops_and_scores_zero(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scenario = synthetic_scenario(root, "synthetic-integrity")
            variant = {"max_iters": 3, "max_review_cycles": 2, "review_stages": [
                {"name": "documenter", "prompt_template": "Document {diff}", "tools": "read,write,edit", "slot": "local"}]}
            calls = []
            def fake(
                name: str,
                _model: str,
                _url: str,
                _key: str | None,
                _prompt: str,
                _tools: str,
                ws: Path,
                _out: Path,
                _timeout: int,
                _max_turns: int = 0,
            ) -> tuple[int, str, dict[str, Any]]:
                calls.append(name)
                target = "app.py" if name.startswith("implementer") else "test_app.py"
                (ws / target).write_text("VALUE = 2\n" if target == "app.py" else "assert True\n")
                return 0, "ok", {"status": "completed"}
            result = run_launch(root, scenario, variant, fake)
        self.assertEqual(calls, ["implementer-1", "documenter-1"])
        self.assertEqual((result["outcome"], result["accepted"], result["valid"], result["score_profile"]["delivered_acceptance"],
                          result["pass_at_1"], result["pass_at_n"]), ("integrity_violation", False, True, 0.0, False, False))

    def test_implementer_timeout_stays_non_convergence(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scenario = synthetic_scenario(root, "synthetic-nonconv")
            variant = {"max_iters": 3, "review_stages": [], "max_review_cycles": 0}
            def fake(*_a: object, **_k: object) -> tuple[int, str, dict[str, Any]]:
                return 124, "", {"status": "launch-timeout"}
            result = run_launch(root, scenario, variant, fake, "lean")
        self.assertEqual((result["outcome"], result["score_profile"]["outcome"], result["accepted"], result["valid"],
                          result["iters"], result["infrastructure_failures"]), ("non_convergence", "non_convergence", False, True, 1, []))

    def test_direct_cli_help_reports_options(self) -> None:
        script = Path(flow.__file__).resolve()
        result = subprocess.run([sys.executable, str(script), "--help"], check=False, cwd=script.parents[3], capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, "--scenario" in result.stdout), (0, True), result.stderr)

    def test_missing_review_stages_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.object(flow, "launch_stage", side_effect=AssertionError):
            root = Path(temp)
            with self.assertRaises(ValueError):
                flow.run_flow(synthetic_scenario(root, "x"), "full", {"max_iters": 1}, flow_args(root))

    def test_dry_run_preview_never_launches_or_accepts(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = flow_args(root, iters=1)
            args.dry_run = True
            env = {real_issues.SCRATCH_ENV: str(root / "scratch")}
            with patch.dict(os.environ, env), patch.object(flow, "launch_stage", side_effect=AssertionError):
                result = flow.run_flow(synthetic_scenario(root, "dry"), "lean", {"review_stages": []}, args)
        self.assertEqual((result["accepted"], result["pass_at_n"], result["iters"], result["iteration_history"][0]["pass"]), (False, False, 1, False))


class GateDecisionTests(unittest.TestCase):
    """Fail-closed review gates keep delivery truthful."""

    def _run(
        self,
        verdicts: Iterable[str],
        *,
        cycles: int = 2,
        iters: int = 3,
        impl_events: Iterable[tuple[int, str, dict[str, Any], bool]] | None = None,
        reuse: bool = False,
        gate_cases: Iterable[tuple[str | None, str, str, str | None]] | None = None,
    ) -> tuple[dict[str, Any], list[str], Path, Path, dict[str, Any] | None]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        scenario = synthetic_scenario(root, "synthetic-gate")
        names = ("reviewer", "architect-review")
        variant = {"max_iters": iters, "max_review_cycles": cycles, "review_stages": [{"name": n, "prompt_template": "Review {diff}", "tools": "read"} for n in names]}
        config = root / "flow.json"
        config.write_text(json.dumps({"scenarios": {scenario["name"]: {"variants": {"full": {"review_stages": [{"name": n} for n in names]}}}}}))
        args, seq, prompts = flow_args(root, iters=iters), iter(verdicts), []
        events = iter(impl_events) if impl_events is not None else None
        cases = iter(gate_cases) if gate_cases is not None else None

        def fake(
            name: str,
            _model: str,
            _url: str,
            _key: str | None,
            prompt: str,
            _tools: str,
            ws: Path,
            out: Path,
            _timeout: int,
            _max_turns: int = 0,
        ) -> tuple[int, str, dict[str, Any]]:
            if not name.startswith("implementer"):
                text, fallback = next(seq, ""), (None, "stop", "", "stop")
                override, reason, prior, md_reason = next(cases, fallback) if cases else fallback
                if override is not None:
                    text = override
                md = {"status": "completed"} | ({} if md_reason is None else {"stop_reason": md_reason})
                gate_evidence(out, text, reason, prior)
                return 0, text, md
            prompts.append(prompt)
            default = (0, "done", {"status": "completed"}, True)
            rc, text, md, truth = next(events, default) if events else default
            (ws / "app.py").write_text("VALUE = 2\n" if truth else "VALUE = 1\n")
            return rc, text, md

        cached = None
        with patch.dict(os.environ, {real_issues.SCRATCH_ENV: str(root / "scratch")}), patch.object(flow, "launch_stage", fake):
            result = flow.run_flow(scenario, "full", variant, args)
            if reuse:
                with patch.object(flow, "launch_stage", side_effect=AssertionError):
                    cached = flow.run_flow(scenario, "full", variant, args)
                cache = root / "out" / "synthetic-gate" / "full" / "eval.json"
                original, broken = cache.read_text(), json.loads(cache.read_text())
                broken.pop("iteration_history")
                cache.write_text(json.dumps(broken))
                with self.assertRaises(ValueError):
                    flow.run_flow(scenario, "full", variant, args)
                cache.write_text(original)
        return result, prompts, root, config, cached

    def test_verdict_parser_is_exact(self) -> None:
        parse = flow.parse_review_decision
        cases = {"text\nVERDICT: APPROVE": "approve", "VERDICT: RETURN because x": "return", 'He wrote "VERDICT: APPROVE"': "unclear",
                 "VERDICT: APPROVE\nVERDICT: RETURN x": "unclear", "VERDICT: APPROVE\nprose after verdict": "unclear", "```\nVERDICT: APPROVE\n```": "unclear",
                 "    VERDICT: APPROVE": "unclear", "```\nVERDICT: APPROVE": "unclear", "~~~\nVERDICT: APPROVE": "unclear", "VERDICT: APPROVE\n```\ntext\n```": "unclear", "VERDICT: APPROVED": "unclear", "": "unclear"}
        for text, expected in cases.items():
            self.assertEqual(parse(text), expected)

    def test_gate_requires_terminal_turn_and_metadata(self) -> None:
        cases = [("model failed", "error", "VERDICT: APPROVE", "error"), ("", "stop", "", "stop"), ("    VERDICT: APPROVE", "stop", "", "stop"),
                 ("VERDICT: APPROVE", "length", "", "stop"), ("VERDICT: APPROVE", "stop", "", None)]
        for case in cases:
            result, *_ = self._run(["VERDICT: APPROVE"] * 2, cycles=1, gate_cases=iter([case]))
            stage = next(s for s in result["stages"] if s.get("phase") == "review" and s.get("name") == "reviewer")
            self.assertEqual((result["accepted"], stage["decision"]), (False, "unclear"))

    def test_two_gates_need_both_approvals(self) -> None:
        result, *_ = self._run(["VERDICT: APPROVE"] * 2)
        decisions = [s["decision"] for s in result["stages"] if s.get("phase") == "review"]
        self.assertEqual((result["accepted"], result["correction_requests"], result["review_cycles"], decisions), (True, 0, 1, ["approve", "approve"]))

    def test_missing_approval_blocks_and_keeps_functional_progress(self) -> None:
        result, prompts, *_ = self._run(["VERDICT: APPROVE", "no verdict on this gate"], cycles=1)
        self.assertEqual((result["accepted"], result["correction_requests"], len(prompts), result["hidden_passed"],
                          result["hidden_total"], result["hidden_passed"] > 0, result["outcome"], result["valid"]),
                         (False, 1, 1, result["hidden_total"], result["hidden_total"], True, "non_convergence", True))
        self.assertFalse(result["pass_at_1"] or result["pass_at_n"] or result["score_profile"]["pass_at_n"])

    def test_return_then_approve_delivers_feedback(self) -> None:
        result, prompts, *_ = self._run(
            ["VERDICT: RETURN contract violation"] + ["VERDICT: APPROVE"] * 3)
        self.assertEqual((result["accepted"], result["correction_requests"], result["review_cycles"], result["pass_at_1"],
                          result["pass_at_n"], len(prompts)), (True, 1, 2, False, True, 2))
        self.assertTrue(all(text in prompts[1] for text in ("contract violation", "REVIEW GATE RETURNED")))

    def test_final_stop_results_are_not_retried(self) -> None:
        good = {"pass": True, "integrity_ok": True, "evaluation_invalid": False, "checks": [], "hidden_passed": 1, "hidden_total": 1, "requirements": {}, "requirement_progress": {}, "symptom_tail": ""}
        for bad, outcome in (({"pass": False, "evaluation_invalid": True}, "infrastructure_failure"), ({"pass": False, "integrity_ok": False}, "integrity_violation")):
            with patch.object(flow.real_issues, "evaluate", side_effect=[good, good | bad]):
                result, prompts, *_ = self._run(["VERDICT: APPROVE"] * 2)
            self.assertEqual((len(prompts), result["accepted"], result["outcome"]),
                             (1, False, outcome))

    def test_veto_is_a_valid_unsuccessful_run(self) -> None:
        result, *_ = self._run(["VERDICT: RETURN contract violation", "VERDICT: APPROVE"], cycles=1)
        self.assertEqual((result["accepted"], result["valid"], result["infrastructure_failures"], result["outcome"]), (False, True, [], "non_convergence"))

    def test_producer_record_reuses_cache_and_rejects_stale_proof(self) -> None:
        events = [(0, "first failure", {"status": "completed"}, False),
                  (0, "done", {"status": "completed"}, True)]
        result, _, root, config, cached = self._run(
            ["VERDICT: APPROVE"] * 2, cycles=1, impl_events=events, reuse=True)
        self.assertEqual((result["accepted"], result["iters"], result["review_cycles"]), (True, 2, 1))
        self.assertEqual(cached, result)
        out = root / "out"
        cache = out / "synthetic-gate" / "full" / "eval.json"
        argv = ["cmd", "--config", str(config), "--scenario", "synthetic-gate", "--variant", "full", "--out", str(out)]
        doc = json.loads(cache.read_text())
        self.assertTrue(validate_results.validate_command_results("flow", argv)["ok"])
        def gated(r: dict[str, Any]) -> list[dict[str, Any]]:
            return [s for s in r["stages"] if s["name"] in ("reviewer", "architect-review")]
        mutations = (lambda r: r.update(stages=[s for s in r["stages"] if s["name"] != "architect-review"]),
                     lambda r: [s.update(round=0) for s in gated(r)], lambda r: [s.pop("terminal_reason") for s in gated(r)])
        for mutate in mutations:
            record = json.loads(json.dumps(doc))
            mutate(record)
            cache.write_text(json.dumps(record))
            self.assertFalse(validate_results.validate_command_results("flow", argv)["ok"])


if __name__ == "__main__":
    unittest.main()
