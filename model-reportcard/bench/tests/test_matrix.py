"""Tests for the mainline matrix configuration and dry-run command builder."""

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

import matrix


class MatrixConfigTests(unittest.TestCase):
    """The tracked matrix selects the agreed compact slices."""

    def test_matrix_tasks_and_commands(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "matrix.toml"
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual((len(config["bank_a"]["role_chain"]), len(config["bank_a"]["real_issues"]), len(config["bank_b"]["spec_tasks"]), len(config["bank_b"]["polyglot_exercises"]), len(config["bank_b"]["pm_tasks"]), config["samplers"]["glm5.3-flash"]["reasoning_effort"], "polyglot" in config["watchdogs"], config["shortlist"]["solo"]), (2, 2, 3, 8, 8, "low", True, ["Qwen4-35B-A3B"]))
        args = SimpleNamespace(
            out_dir=str(Path(tempfile.gettempdir()) / "matrix-out"),
            iter_timeout=None,
            task_timeout=None,
            role_config="role.json",
            real_config="real.json",
            flow_config="flow.json",
            cloud_model=None,
            cloud_base_url=None,
            cloud_api_key_file=None,
            base_url="http://127.0.0.1:8080/v1",
            model="local-model",
            parallel=1,
            host="radiance",
            model_key=None,
            execution_mode="unrecorded",
            api_key_file=None,
        )
        commands = matrix.build_commands(config, "all", None, args)
        suites = [name for name, _argv in commands]
        self.assertEqual(
            suites,
            [
                "role_chain",
                "real_issues",
                "real_issues",
                "real_issues",
                "real_issues",
                "approval",
                "flow",
                "flow",
                "spec",
                "spec",
                "spec",
                "polyglot",
                "pm_meeting",
                "long_context",
                "long_context",
                "capacity",
                "agentperf",
            ],
        )
        self.assertEqual((len({a[a.index("--out") + 1] for n, a in commands if n == "spec"}), len({a[a.index("--out") + 1] for n, a in commands if n == "real_issues"})), (3, 4))


    def test_per_suite_budgets_and_watchdogs(self) -> None:
        config = {
            "defaults": {"max_iters": 1, "iter_timeout_s": 1800, "task_timeout_s": 1800},
            "watchdogs": {"polyglot": 16500, "pm_meeting": 4500},
            "bank_a": {
                "real_issues": ["csharp-utils-sql-cache"],
                "real_modes": ["raw"],
                "real_max_iters": 3,
                "real_iter_timeout_s": 1800,
            },
            "bank_b": {
                "spec_tasks": ["ocaml-effects-scheduler"],
                "spec_max_iters": 1,
                "spec_iter_timeout_s": 1800,
                "polyglot_exercises": ["rust-macros"],
                "polyglot_max_iters": 1,
                "polyglot_iter_timeout_s": 1800,
                "pm_tasks": ["wb-pm-000"],
                "pm_task_timeout_s": 900,
                "agentperf_concurrency": [1],
            },
        }
        args = SimpleNamespace(
            out_dir=str(Path(tempfile.gettempdir()) / "matrix-out"),
            iter_timeout=None,
            task_timeout=None,
            role_config=None,
            real_config="real.json",
            flow_config=None,
            cloud_model=None,
            cloud_base_url=None,
            cloud_api_key_file=None,
            base_url="http://127.0.0.1:8080/v1",
            model="local-model",
            parallel=1,
            host="radiance",
            model_key=None,
            execution_mode="packed",
            api_key_file=None,
        )
        commands = matrix.build_commands(config, "all", None, args)
        by_suite = dict(commands)
        real = by_suite["real_issues"]
        self.assertEqual(real[real.index("--max-iters") + 1], "3")
        self.assertEqual(real[real.index("--iter-timeout") + 1], "1800")
        poly = by_suite["polyglot"]
        self.assertEqual(poly[poly.index("--max-iters") + 1], "1")
        self.assertEqual(poly[poly.index("--iter-timeout") + 1], "1800")
        pm = by_suite["pm_meeting"]
        self.assertEqual(pm[pm.index("--task-timeout") + 1], "900")
        spec = by_suite["spec"]
        self.assertEqual(spec[spec.index("--max-iters") + 1], "1")
        self.assertNotIn("qmsum", " ".join(pm))

    def test_long_context_escalation_requires_headroom(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "summary.json"
            path.write_text(json.dumps({"bands": [{"status": "supported", "residency_changed": False, "vram_free_gb_after": 3.0}]}))
            self.assertTrue(matrix.long_context_escalation_allowed(path))
            path.write_text(json.dumps({"bands": [{"status": "supported", "residency_changed": False, "vram_free_gb_after": 1.0}]}))
            self.assertFalse(matrix.long_context_escalation_allowed(path))
            path.write_text(json.dumps({"bands": [{"status": "supported", "residency_changed": False, "vram_free_gb_after": None}]}))
            self.assertFalse(matrix.long_context_escalation_allowed(path))
            path.write_text(json.dumps({"bands": [{"status": "aborted_fail_closed"}]}))
            self.assertFalse(matrix.long_context_escalation_allowed(path))
            path.write_text(
                json.dumps(
                    {
                        "bands": [
                            {"status": "supported", "residency_changed": False, "vram_free_gb_after": 4.0},
                            {"status": "degraded_recall", "residency_changed": False, "vram_free_gb_after": 4.0},
                        ],
                    },
                ),
            )
            self.assertFalse(matrix.long_context_escalation_allowed(path))
            path.write_text(
                json.dumps(
                    {
                        "bands": [
                            {"status": "supported", "residency_changed": False, "vram_free_gb_after": 4.0},
                            {"status": "unsupported", "reason": "exceeds_advertised_max_len (500000+16384 > 262144)"},
                        ],
                    },
                ),
            )
            self.assertTrue(matrix.long_context_escalation_allowed(path))


if __name__ == "__main__":
    unittest.main()
