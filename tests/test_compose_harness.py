import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "compose_harness.py"
_spec = importlib.util.spec_from_file_location("compose_harness", SCRIPT)
compose_harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compose_harness)

HOME = "/home/u"
HOST = "git.example.internal"
HARNESS = f"""
[harness]
targets = ["claude", "opencode", "codex"]
protected_branches = ["main", "refactor"]
host_api = ["{HOST}"]
check = [["just", "check"]]
build = [["just", "build"]]
decision_records = ["docs/adr/*"]
"""
OUTPUTS = (".claude/settings.json", ".opencode/opencode.json", ".codex/rules/agentic.rules")
SHELL_ROLES = ("principal", "implementer", "bug-squasher", "documenter", "reviewer", "security-reviewer",
               "performance-reviewer", "architect-reviewer")
READERS = ("reviewer", "security-reviewer", "performance-reviewer", "architect-reviewer")


def wildcard(pattern: str) -> re.Pattern:
    """OpenCode and Claude Code Bash wildcards: `*` crosses everything; a trailing ` *` also matches the bare command."""
    for prefix in ("~/", "$HOME/"):
        if pattern.startswith(prefix):
            pattern = HOME + "/" + pattern[len(prefix):]
    body, tail = (pattern[:-2], "( .*)?") if pattern.endswith(" *") else (pattern, "")
    return re.compile("".join(".*" if c == "*" else re.escape(c) for c in body) + tail, re.S)


def opencode(rules, subject):
    """OpenCode 1.x: the last matching rule wins; a string is the action for everything."""
    if isinstance(rules, str):
        return rules
    found = None
    for pattern, action in rules.items():
        if wildcard(pattern).fullmatch(subject):
            found = action
    return found


def claude_path(pattern: str, path: str) -> bool:
    """Claude Code Read and Edit rules: gitignore-style; a pattern with no slash matches any basename."""
    rx = re.compile(re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*"))
    return bool(rx.fullmatch(path) or ("/" not in pattern and rx.fullmatch(path.rsplit("/", 1)[-1])))


def claude(perms, tool, subject):
    """Claude Code: any deny wins, then ask, then allow; None means the default prompt."""
    for decision in ("deny", "ask", "allow"):
        for rule in perms[decision]:
            name, arg = re.fullmatch(r"(\w+)\((.*)\)", rule).groups()
            if name != tool:
                continue
            if tool == "Bash" and wildcard(arg).fullmatch(subject):
                return decision
            if tool in ("Read", "Edit") and claude_path(arg, subject):
                return decision
            if tool == "WebFetch" and arg == "domain:" + re.sub(r"^\w+://([^/]+).*", r"\1", subject):
                return decision
    return None


class ComposeHarnessTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_main(self, *args, harness=HARNESS, publication=""):
        self.write(".agentic/agentic.toml", f'languages = ["python"]\n{publication}\n{harness}')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = compose_harness.main(["--root", str(self.root), *args])
        self.err = err.getvalue()
        return code

    def composed(self, **kwargs):
        self.assertEqual(self.run_main(**kwargs), 0, self.err)
        settings = json.loads((self.root / OUTPUTS[0]).read_text(encoding="utf-8"))
        agents = json.loads((self.root / OUTPUTS[1]).read_text(encoding="utf-8"))["agent"]
        self.perms, self.roles = settings["permissions"], {role: v["permission"] for role, v in agents.items()}
        return settings, self.roles

    def both(self, cmd, role="implementer"):
        """The Claude Code decision and the OpenCode decision for role on one shell command."""
        return claude(self.perms, "Bash", cmd), opencode(self.roles[role]["bash"], cmd)

    def assert_fails(self, harness=HARNESS, needle=""):
        self.assertEqual(self.run_main(harness=harness), 2)
        self.assertIn(needle, self.err)
        for name in OUTPUTS:
            self.assertFalse((self.root / name).exists(), name)

    def test_publisher_pushes_own_branch_reader_cannot(self):
        self.composed()
        for cmd in ("git push -u origin feat/x", "git push -u origin feat/x --follow-tags",
                    "git push -u origin feat/x-fuzz", "git commit -m x"):
            self.assertEqual(self.both(cmd), ("allow", "allow"), cmd)
            self.assertEqual(self.both(cmd, "reviewer")[1], "deny", cmd)
        self.assertEqual(self.roles["architect"]["bash"], "deny")

    def test_protected_branch_denied_everywhere(self):
        self.composed()
        for cmd in ("git push -u origin main", "git push -u origin fix:main", "git push -u origin HEAD:refs/heads/main",
                    "git push -u origin main -v", "git push origin refactor", "git push -u origin 'main'",
                    'git push -u origin "main"', "git push -u origin ma''in", "git push -u origin $B",
                    "git push origin ma\\in", "git push origin {main,x}", "git push origin [m]ain",
                    "git push origin `echo main`", f"curl https://{HOST}/api/v1/repos", f"wget {HOST}"):
            for role in SHELL_ROLES:
                self.assertEqual(self.both(cmd, role), ("deny", "deny"), (role, cmd))
        self.assertEqual(claude(self.perms, "WebFetch", f"https://{HOST}/api/v1/repos"), "deny")

    def test_force_delete_abbreviations_and_program_options_denied(self):
        self.composed()
        for cmd in ("git push -f origin x", "git push --force-with-lease", "git push -d origin x", "git push origin +x",
                    "git push -u origin --mir", "git push -u origin --al", "git push -u origin --bra",
                    "git push -u origin --branches", "git push -u origin x --del", "git push -u origin x -uf",
                    "git push -u origin x -fu", "git push -u origin x --no-verif", "git push -u origin x --pru",
                    "git push -u origin x --receive-pack=c", "git push -u origin x --exec=c",
                    "git fetch --upload-pack=c .", "git commit -n -m x", "git commit -m x --no-veri",
                    "cat .env", "grep KEY ./.env", "cat prod.env", "printenv", "env", "cat ~/.ssh/id_rsa"):
            self.assertEqual(self.both(cmd), ("deny", "deny"), cmd)

    def test_prompts(self):
        self.composed()
        self.assertEqual(self.both("git commit --amend"), ("ask", "ask"))
        self.assertEqual(self.both("git commit --amend", "reviewer")[1], "deny")
        for cmd in ("git fetch origin", "git commit-tree x", "just checkout", "rg process.env src"):
            self.assertEqual(self.both(cmd), (None, "ask"), cmd)
            self.assertEqual(self.both(cmd, "reviewer")[1], "deny", cmd)

    def test_reader_git_reads_are_word_bound(self):
        self.composed()
        for cmd in ("git status", "git diff", "git diff HEAD~1", "git log -3", "ls", "ls -la src"):
            self.assertEqual(self.both(cmd, "security-reviewer")[1], "allow", cmd)
        for cmd in ("git log -1 --output=x", "git log --format=x --out=y", "git difftool -y -x c a b",
                    "git diff --no-index a b", "git diff --ext-diff", "git show --textconv x", "lsof",
                    "git diff-tree x"):
            claude_says, opencode_says = self.both(cmd, "security-reviewer")
            self.assertEqual(opencode_says, "deny", cmd)
            self.assertNotEqual(claude_says, "allow", cmd)

    def test_project_grants_by_class_cannot_lift_reader_tail(self):
        self.composed()
        self.assertEqual([self.both("just check", "reviewer"), self.both("just build", "reviewer"), self.both("just build")],
                         [("allow", "allow"), ("allow", "deny"), ("allow", "allow")])
        grants = ('[["git", "push"], ["git", "add"], ["git", "stash"], ["python3", "-m", "unittest"],'
                  ' ["python3", "scripts/compose_harness.py", "--check"]]')
        self.composed(harness=HARNESS.replace('[["just", "check"]]', grants))
        self.assertEqual([self.both("python3 scripts/compose_harness.py --check"),
                          self.both("python3 scripts/compose_harness.py")], [("allow", "allow"), (None, "ask")])
        for cmd in ("git push -u origin x", "git add -- x", "git commit -m x"):
            self.assertEqual(self.both(cmd, "reviewer")[1], "deny", cmd)
        self.assertEqual(self.both("git stash", "reviewer")[1], "allow")
        self.assertEqual(self.both("git push origin main")[1], "deny")

    def test_reads_edits_and_tail_order(self):
        settings, roles = self.composed()
        for path in (".env", "~/.ssh/id_ed25519", "~/.codex/config.toml"):
            self.assertEqual(claude(settings["permissions"], "Read", path), "deny", path)
            for role in roles:
                self.assertEqual(opencode(roles[role]["read"], path.replace("~", HOME)), "deny", (role, path))
        self.assertEqual(opencode(roles["implementer"]["edit"], ".env"), "deny")
        self.assertEqual(claude(settings["permissions"], "Edit", ".env"), "deny")
        for path in (".agentic/agentic.toml", "core/harness/claude.toml", ".claude/settings.json"):
            self.assertEqual(claude(settings["permissions"], "Edit", path), "ask", path)
        for role, path, action in (("reviewer", "src/x.py", "deny"), ("reviewer", "agent-artifacts/iteration-1/r", "allow"),
                                   ("reviewer", "agent-artifacts/iteration-1/worktree/x", "deny"),
                                   ("architect", "docs/adr/x.md", "allow"), ("reviewer", "docs/adr/x.md", "deny"),
                                   ("implementer", "src/x.py", "allow"), ("principal", "src/x.py", "ask")):
            self.assertEqual(opencode(roles[role]["edit"], path), action, (role, path))
        for role in SHELL_ROLES:
            actions = list(roles[role]["bash"].items())
            last_allow = max(i for i, (_, a) in enumerate(actions) if a == "allow")
            self.assertEqual(actions[last_allow + 1][0], "git *--no-ver*", role)
            if role in READERS:
                self.assertEqual(actions[-1], ("git push*", "deny"), role)

    def test_only_listed_targets_codex_rules_and_jsonc_root(self):
        self.assertEqual(self.run_main(harness=""), 0)
        self.assertEqual(self.run_main(harness=HARNESS.replace('"claude", "opencode", "codex"', '"claude"')), 0)
        self.assertEqual([(self.root / name).exists() for name in OUTPUTS], [True, False, False])
        self.write("opencode.jsonc", '{\n  // models\n  "$schema": "https://opencode.ai/config.json", /* x */\n'
                                     '  "agent": {"reviewer": {"model": "a//b"},},\n}\n')
        self.assertEqual(self.run_main(), 0, self.err)
        text = (self.root / OUTPUTS[2]).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Generated"))
        self.assertIn('"origin", ["main", "refactor"]]', text)
        self.assertNotIn("{", text)

    def test_attribution(self):
        for publication in ("", '[publication]\nattribution = "none"'):
            off = self.composed(publication=publication)[0]["attribution"]
            self.assertEqual(off, {"commit": "", "pr": "", "sessionUrl": False})
        self.write(OUTPUTS[0], json.dumps({"hooks": {"x": 1}, "permissions": {"defaultMode": "plan", "allow": ["Old"]},
                                           "attribution": {"commit": ""}}))
        settings, _ = self.composed(publication='[publication]\nattribution = "allow"')
        self.assertNotIn("attribution", settings)
        self.assertEqual(settings["hooks"], {"x": 1})
        self.assertEqual(settings["permissions"]["defaultMode"], "plan")
        self.assertNotIn("Old", settings["permissions"]["allow"])

    def test_check_reports_drift_and_writes_nothing(self):
        self.assertEqual(self.run_main("--check"), 1)
        self.assertIn(OUTPUTS[0], self.err)
        self.assertFalse(any((self.root / name).exists() for name in OUTPUTS))
        self.assertEqual([self.run_main(), self.run_main("--check")], [0, 0], self.err)
        self.write(OUTPUTS[2], "# edited\n")
        self.assertEqual(self.run_main("--check"), 1)
        self.assertEqual((self.root / OUTPUTS[2]).read_text(encoding="utf-8"), "# edited\n")

    def test_bad_values_fail_closed(self):
        cases = {
            "token": HARNESS.replace('["just", "check"]', '["just", "check;rm"]'),
            "host": HARNESS.replace(HOST, HOST + "/x"),
            "branch": HARNESS.replace('"refactor"', '"re fac"'),
            "target": HARNESS.replace('"codex"]', '"codex", "vim"]'),
            "key": HARNESS + 'extra = ["x"]\n',
            "protected_branches": HARNESS.replace('protected_branches = ["main", "refactor"]', ""),
            "protected_branches ": HARNESS.replace('["main", "refactor"]', "[]"),
            "host_api": HARNESS.replace(f'host_api = ["{HOST}"]', ""),
            "host_api ": HARNESS.replace(f'["{HOST}"]', "[]"),
            "two tokens": HARNESS.replace('["just", "build"]', '["just"]'),
            "shell": HARNESS.replace('["just", "build"]', '["bash", "x.sh"]'),
            "wrapper": HARNESS.replace('["just", "build"]', '["xargs", "rm"]'),
            "inline code": HARNESS.replace('["just", "build"]', '["python3", "-c", "x"]'),
            "inline code ": HARNESS.replace('["just", "build"]', '["python3", "-m"]'),
            "[publication]": 'publication = "x"\n' + HARNESS,
            "Bash(git commit *)": HARNESS.replace('[["just", "check"]]', '[["git", "commit"]]'),
            "git status *": HARNESS.replace('[["just", "check"]]', '[["git", "status"]]'),
            "iteration-*": HARNESS.replace('["docs/adr/*"]', '["agent-artifacts/iteration-*"]'),
        }
        for needle, harness in cases.items():
            with self.subTest(needle):
                self.assert_fails(harness, needle.strip())

    def test_hand_set_or_broken_opencode_config_fails(self):
        cases = {"opencode.jsonc": '{\n  // c\n  "agent": {"reviewer": {"permission": {"bash": "allow"}}},\n}\n',
                 ".opencode/agents/reviewer.md": "---\nmodel: x\npermission:\n  bash: allow\n---\nbody\n",
                 "opencode.json": "{ nope"}
        for name, text in cases.items():
            with self.subTest(name):
                self.write(name, text)
                self.assert_fails(needle=name)
                (self.root / name).unlink()

    def test_foreign_or_blocked_output_writes_nothing(self):
        self.write(OUTPUTS[1], json.dumps({"agent": {"reviewer": {"model": "x"}}}))
        self.assertEqual(self.run_main(), 2)
        self.assertIn(OUTPUTS[1], self.err)
        self.assertFalse((self.root / OUTPUTS[0]).exists())
        (self.root / OUTPUTS[1]).unlink()
        (self.root / ".opencode").rmdir()
        self.write(".opencode", "a file where a directory belongs")
        self.assertEqual(self.run_main(), 2)
        self.assertIn(OUTPUTS[1], self.err)
        self.assertFalse((self.root / OUTPUTS[0]).exists())
        (self.root / ".opencode").unlink()
        (self.root / OUTPUTS[0]).mkdir(parents=True)
        self.assertEqual(self.run_main("--check"), 2)
        self.assertFalse((self.root / OUTPUTS[1]).exists())

    def test_broken_claude_settings_fail(self):
        for text in ("{ nope", "[]", '{"permissions": []}'):
            with self.subTest(text):
                self.write(OUTPUTS[0], text)
                self.assertEqual(self.run_main(), 2)
                self.assertIn(OUTPUTS[0], self.err)
                self.assertEqual((self.root / OUTPUTS[0]).read_text(encoding="utf-8"), text)
                self.assertFalse((self.root / OUTPUTS[1]).exists())


if __name__ == "__main__":
    unittest.main()
