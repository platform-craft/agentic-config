import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FLAKE = (REPO / "flake.nix").read_text(encoding="utf-8")
# One hook home (Gate 2): the hook text is read from flake.nix, never duplicated here. A reformatted
# hook fails the extraction, which is the drift guard. ${self.outPath} is replaced with a fake store.
_MATCH = re.search(r"consumerShellHook = ''(.*?)'';", FLAKE, re.DOTALL)
if _MATCH is None:
    msg = "flake.nix: no `consumerShellHook = '' ... '';` binding found"
    raise LookupError(msg)
HOOK = _MATCH.group(1)
PROBE = "\nprintf '%s' \"${AGENTIC_UPSTREAM_LINKED:-}\"\n"


class ConsumerShellHookTests(unittest.TestCase):
    """The lib.consumerShellHook text run with sh in a scratch git repo against a fake store path."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="consumer hook ")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "repo root"
        self.store = base / "store"
        self.root.mkdir()
        shutil.copytree(REPO / "scripts", self.store / "scripts")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["GIT_CEILING_DIRECTORIES"] = str(base)
        subprocess.run(
            ["git", "init", "-q", str(self.root)],
            check=True,
            env=self.env,
            timeout=30,
        )
        self.link = self.root / ".agentic" / "upstream"

    def run_hook(self, cwd=None, env=None, set_e=False):
        script = HOOK.replace("${self.outPath}", str(self.store)) + PROBE
        return subprocess.run(
            ["sh", *(["-e"] if set_e else []), "-c", script],
            cwd=cwd or self.root,
            env=env or self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_hook_links_and_sets_variable(self):
        result = self.run_hook()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "1")
        self.assertTrue(self.link.is_symlink())
        self.assertEqual(os.readlink(self.link), str(self.store))

    def test_hook_real_directory_clears_variable(self):
        self.link.mkdir(parents=True)
        (self.link / "keep.txt").write_text("mine", encoding="utf-8")
        result = self.run_hook(env=dict(self.env, AGENTIC_UPSTREAM_LINKED="stale"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agentic-config:", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(self.link.is_symlink())
        self.assertEqual([p.name for p in self.link.iterdir()], ["keep.txt"])

    def test_hook_outside_repo_under_set_e(self):
        plain = self.root.parent / "plain dir"
        plain.mkdir()
        result = self.run_hook(cwd=plain, set_e=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(list(plain.iterdir()), [])
        self.assertFalse((self.root / ".agentic").exists())

    def test_hook_collision_and_free_link_twice_under_set_e(self):
        curated = self.store / ".rulesync" / "skills" / ".curated" / "herdr-core"
        curated.mkdir(parents=True)
        (curated / "SKILL.md").write_text("curated\n", encoding="utf-8")

        collided = self.root / ".claude" / "skills" / "herdr-core"
        collided.mkdir(parents=True)
        (collided / "keep.txt").write_text("mine", encoding="utf-8")
        free = self.root / ".agents" / "skills" / "herdr-core"

        for _ in range(2):
            result = self.run_hook(
                set_e=True,
                env=dict(self.env, AGENTIC_UPSTREAM_LINKED="stale"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "1")
            self.assertIn("agentic-config:", result.stderr)
            self.assertFalse(collided.is_symlink())
            self.assertEqual([p.name for p in collided.iterdir()], ["keep.txt"])
            self.assertTrue(free.is_symlink())
            self.assertEqual(os.readlink(free), str(curated))
            self.assertTrue((free / "SKILL.md").exists())


if __name__ == "__main__":
    unittest.main()
