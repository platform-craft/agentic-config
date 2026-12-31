"""Offline format and verifier checks for the Harbor pilot task."""
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from collections.abc import Iterable
from pathlib import Path
from typing import Any

TASK = Path(__file__).resolve().parents[1] / "tasks" / "py-caller-override-isolation"
PIN = "python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf"
class HarborTaskTests(unittest.TestCase):
    def reward(self, ws: Path) -> dict[str, Any]:
        env = dict(os.environ, VERIFIER_REWARD_PATH=str(ws / "reward.json"), PWD=str(ws))
        result = subprocess.run(["bash", str(TASK / "tests" / "test.sh")], check=False, cwd=ws, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads((ws / "reward.json").read_text())

    def workspace(self, root: Path, name: str) -> Path:
        ws = root / name
        (ws / "src").mkdir(parents=True)
        shutil.copyfile(TASK / "environment" / "src" / "configlib.py", ws / "src" / "configlib.py")
        return ws

    def same(self, pairs: Iterable[tuple[Any, Any]]) -> None:
        for actual, expected in pairs:
            self.assertEqual(actual, expected)

    def test_format_and_build_context(self) -> None:
        cfg = tomllib.loads(text := (TASK / "task.toml").read_text())
        self.same([
            (cfg["schema_version"], "1.4"), (cfg["artifacts"], ["/app/src/configlib.py"]),
            ("/" in cfg["task"]["name"], True), (cfg["environment"]["network_mode"], "no-network"),
            (cfg["verifier"]["environment_mode"], "separate"),
            (all(cfg[part]["timeout_sec"] > 0 for part in ("agent", "verifier")), True),
            ("docker_image" in text, False), (text.index("artifacts") < text.index("[task]"), True)])
        self.assertTrue(all(t in (TASK / "tests" / "test.sh").read_text()
                            for t in ("/logs/verifier/reward.json", "VERIFIER_REWARD_PATH")))
        dockerfile = (TASK / "environment" / "Dockerfile").read_text()
        self.assertTrue(dockerfile.startswith(f"FROM {PIN}\n"))
        self.assertIn("COPY src/configlib.py /app/src/configlib.py", dockerfile)
        env = TASK / "environment"
        self.assertEqual(sorted(str(p.relative_to(env)) for p in env.rglob("*")
                                if p.is_file() and "__pycache__" not in p.parts),
                         ["Dockerfile", "src/configlib.py"])
        for name in ("instruction.md", "solution/solve.sh", "solution/configlib.py", "tests/checks.py", "tests/test.sh", "tests/faulty_state_sharing.py"):
            self.assertTrue((TASK / name).is_file(), name)
    def test_seed_fails_reference_passes_faulty_isolation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            seed = self.reward(self.workspace(root := Path(temp), "seed"))
            ref = self.workspace(root, "reference")
            solved = subprocess.run(["bash", str(TASK / "solution" / "solve.sh")], check=False, cwd=ref, capture_output=True, text=True, timeout=30)
            self.assertEqual(solved.returncode, 0, solved.stderr)
            good = self.reward(ref)
            faulty = self.workspace(root, "faulty")
            shutil.copyfile(TASK / "tests" / "faulty_state_sharing.py", faulty / "src" / "configlib.py")
            bad = self.reward(faulty)
            self.same([
                ((seed["acceptance"], seed["override_visible"]), (0.0, 0.0)), (solved.returncode, 0),
                (all(v == 1.0 for v in good.values()), True), (bad["acceptance"], 0.0),
                ((bad["default_unchanged"], bad["thread_isolation"], bad["nested_restore"]), (0.0, 0.0, 0.0)),
                ((bad["override_visible"], bad["sequential_isolation"], bad["reverse_order_isolation"]), (1.0, 0.0, 0.0)),
                (set(good), set(seed))])
if __name__ == "__main__":
    unittest.main()
