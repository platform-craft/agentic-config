"""Compose the shared harness templates in core/harness/ with a repository's [harness] grants into its harness files.

Usage: python3 <agentic-config>/scripts/compose_harness.py [--root <repo>] [--check]

The consumer's tracked .agentic/agentic.toml holds the [harness] table; the composer reads no local overlay.
Exit 0: files written or already in sync, or no [harness] table. Exit 1: --check found drift; nothing written.
Exit 2: an error; every error is printed and nothing is written.

Order of one OpenCode role map. OpenCode uses the last matching rule, so the order is the contract:

    bash map
      1 "*" default: publisher "ask", reader "deny"
      2 shared read allows
      3 publisher allows                       publisher only
      4 project check, then project build      build for publisher only
      5 per language in `languages` order: [opencode.tail], then [shell] deny; a reader gets the tail as deny
      6 shared tail, {branch} and {host} expanded
      7 reader tail                            reader only, after the shared tail
      8 per language: [opencode] reader_deny   reader only
    edit map
      1 edit mode from roles.toml
      2 decision_records allows                architect only
      3 secret paths, deny
    read map
      1 secret paths, deny                     appended after the global read map

A role of class "none" gets "bash": "deny". The reader tail comes after the shared tail, so the tail's --amend
ask cannot loosen a reader deny. A language comes after the project grants and before the shared tail, so a
language ask cannot loosen a shared deny; its [shell] deny comes after its own asks. A reader map gets every
[opencode.tail] entry as deny, so a language ask never reaches a reader.

A language file core/languages/<lang>/harness.toml holds only denies and asks, as shell globs that both harnesses
read the same way: [shell] deny for both, [claude] deny and ask, [opencode.tail] and [opencode] reader_deny.
Claude Code gets each as Bash(<glob>). core/languages/<lang>/codex.rules is appended to the Codex file. A
language with neither file adds nothing. A languages entry needs core/languages/<lang>.md.

A key that two sources produce in one map is an error. Python dicts and the OpenCode deep merge keep a key's first
position, so a duplicate would move a deny before later allows. Claude Code checks deny, then ask, then allow, so
order does not matter there; a project grant equal to a shared entry is still an error.

Accepted limits of this stopgap; branch protection on the host and the watchdog stay the real limits:
- A check grant runs repository code, so a reader runs code it wrote in its iteration directory. Readers still
  cannot stage, commit or push through the shell rules.
- git commit --file can put a secret file into a commit message.
- Bundled short flags such as git commit -nm skip hooks; the watchdog stops them once it is wired.
- A quoted permission key in agent frontmatter goes undetected; a broad decision_records pattern can lift the
  architect's worktree edit deny; an OpenCode "always" reply overrides a deny for the session.
- Language denies match raw text: shell quoting such as ./gradlew 'wrapper' passes them, as it passes the shared
  secret denies.
"""
import argparse
import contextlib
import json
import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "core" / "harness"
LANGUAGES = TEMPLATES.parent / "languages"
LANGUAGE = re.compile(r"[a-z][a-z0-9-]*")
FRAGMENT_KEYS = {"shell": ("deny",), "claude": ("deny", "ask"), "opencode": ("reader_deny", "tail")}
CONFIG = ".agentic/agentic.toml"
CLAUDE = ".claude/settings.json"
OPENCODE = ".opencode/opencode.json"
CODEX = ".codex/rules/agentic.rules"
TARGETS = ("claude", "opencode", "codex")
KEYS = ("targets", "protected_branches", "host_api", "check", "build", "decision_records")
TOKEN = re.compile(r"[A-Za-z0-9._/:=@+-]+")
RUNNERS = ("sh", "bash", "zsh", "dash", "fish", "env", "xargs", "eval", "sudo", "node")  # run any command given
HOST = re.compile(r"[A-Za-z0-9.-]+")
PATH = re.compile(r"[A-Za-z0-9._/*-]+")
JSONC_COMMENT = re.compile(r'("(?:[^"\\]|\\.)*")|//[^\n]*|/\*.*?\*/', re.S)
JSONC_TRAILING_COMMA = re.compile(r'("(?:[^"\\]|\\.)*")|,(\s*[}\]])')
SCHEMA = "https://opencode.ai/config.json"


class ComposeError(Exception):
    """Every problem found before writing, as a list in args[0]; the composer writes nothing when it is raised."""


@dataclass(frozen=True)
class Language:
    """One listed language and its shape-checked harness.toml tables; every table is empty without the file."""

    name: str
    shell_deny: tuple[str, ...] = ()
    claude_deny: tuple[str, ...] = ()
    claude_ask: tuple[str, ...] = ()
    opencode_tail: tuple[tuple[str, str], ...] = ()
    opencode_reader_deny: tuple[str, ...] = ()

    @property
    def source(self) -> str:
        """The fragment path that error messages name."""
        return f"core/languages/{self.name}/harness.toml"


@dataclass(frozen=True)
class Harness:
    """The validated [harness] table and the attribution setting from the tracked agentic.toml."""

    targets: tuple[str, ...]
    branches: tuple[str, ...]
    hosts: tuple[str, ...]
    check: tuple[tuple[str, ...], ...]
    build: tuple[tuple[str, ...], ...]
    decision_records: tuple[str, ...]
    attribution_allowed: bool
    languages: tuple[Language, ...]


@dataclass(frozen=True)
class Output:
    """One composed file: its path relative to the repository root and its full text."""

    path: str
    text: str


class RuleMap:
    """An ordered rule map that refuses a key two sources produce."""

    def __init__(self, where: str, problems: list[str]):
        self.where = where
        self.problems = problems
        self.rules: dict[str, str] = {}
        self.sources: dict[str, str] = {}

    def add(self, source: str, entries: Iterable[tuple[str, str]]) -> None:
        """Append entries in order; a key already present is a problem naming both sources."""
        for key, action in entries:
            if key in self.rules:
                self.problems.append(f"{self.where}: {key!r} comes from both {self.sources[key]} and {source}")
                continue
            self.rules[key] = action
            self.sources[key] = source


def strip_jsonc(text: str) -> str:
    """JSONC to JSON for detection only: drop comments and trailing commas outside strings."""
    text = JSONC_COMMENT.sub(lambda m: m[1] or " ", text)
    return JSONC_TRAILING_COMMA.sub(lambda m: m[1] or m[2], text)


def read_json(root: Path, name: str, problems: list[str], jsonc: bool = False) -> object | None:
    """Parse a JSON or JSONC file; None when it is missing or broken, and a broken file is a problem."""
    path = root / name
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(strip_jsonc(text) if jsonc else text)
    except (OSError, ValueError) as e:
        problems.append(f"{name}: cannot read: {e}")
        return None


def load_toml(path: Path) -> dict:
    """Parse a TOML file; an unreadable or invalid file is a ComposeError."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ComposeError([f"{path}: {e}"]) from e


def _strings(table: dict, key: str, pattern: re.Pattern, required: bool, problems: list[str]) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append(f"[harness] {key}: must be a list of strings")
        return ()
    if required and not value:
        problems.append(f"[harness] {key}: missing or empty")
    for v in value:
        if not pattern.fullmatch(v):
            problems.append(f"[harness] {key}: bad value {v!r}")
    return tuple(value)


def _grants(table: dict, key: str, problems: list[str]) -> tuple[tuple[str, ...], ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(g, list) and g for g in value):
        problems.append(f"[harness] {key}: must be a list of non-empty token lists")
        return ()
    for grant in value:
        for token in grant:
            if not isinstance(token, str) or not TOKEN.fullmatch(token):
                problems.append(f"[harness] {key}: bad token {token!r}")
        python = len(grant) > 1 and re.fullmatch(r"python[0-9.]*", str(grant[0]))
        inline = python and str(grant[1]).startswith("-") and (grant[1] != "-m" or len(grant) < 3)
        if len(grant) < 2 or grant[0] in RUNNERS or inline:
            problems.append(f"[harness] {key}: {grant} needs two tokens, no shell or wrapper, and no inline code")
    return tuple(tuple(g) for g in value)


def load_language(name: str, problems: list[str]) -> Language:
    """Shape-check one language's harness.toml: known tables and keys, non-empty globs, a tail of deny or ask."""
    lang = Language(name)
    path = LANGUAGES / name / "harness.toml"
    fields = {}
    for section, table in (load_toml(path) if path.is_file() else {}).items():
        if section not in FRAGMENT_KEYS or not isinstance(table, dict):
            problems.append(f"{lang.source}: unknown table [{section}]")
            continue
        for key, value in table.items():
            if key not in FRAGMENT_KEYS[section]:
                problems.append(f"{lang.source}: unknown key [{section}] {key}")
            elif key == "tail":
                if not (isinstance(value, dict) and all(g and a in ("deny", "ask") for g, a in value.items())):
                    problems.append(f"{lang.source}: [opencode.tail] must map non-empty globs to deny or ask")
                    continue
                fields["opencode_tail"] = tuple(value.items())
            elif not (isinstance(value, list) and all(isinstance(g, str) and g for g in value)):
                problems.append(f"{lang.source}: [{section}] {key} must be a list of non-empty globs")
            else:
                fields[f"{section}_{key}"] = tuple(value)
    return Language(name, **fields)


def load_languages(config: dict, problems: list[str]) -> tuple[Language, ...]:
    """The top-level languages list, in order; each entry needs core/languages/<name>.md."""
    names = config.get("languages", [])
    if not isinstance(names, list) or not all(isinstance(n, str) and LANGUAGE.fullmatch(n) for n in names):
        problems.append(f"languages: must be a list of names matching {LANGUAGE.pattern}")
        return ()
    found = []
    for name in names:
        if not (LANGUAGES / f"{name}.md").is_file():
            problems.append(f"languages: no language pack core/languages/{name}.md for {name!r}")
            continue
        found.append(load_language(name, problems))
    return tuple(found)


def load_harness(root: Path) -> Harness | None:
    """Read and validate [harness] from the tracked agentic.toml; None when the table is absent."""
    config = load_toml(root / CONFIG)
    table = config.get("harness")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ComposeError(["[harness] must be a table"])
    problems = [f"[harness] unknown key {k!r}" for k in table if k not in KEYS]
    publication = config.get("publication", {})
    if not isinstance(publication, dict):
        problems.append("[publication] must be a table")
        publication = {}
    targets = _strings(table, "targets", re.compile("|".join(TARGETS)), False, problems)
    harness = Harness(
        targets=targets,
        branches=_strings(table, "protected_branches", TOKEN, bool(targets), problems),
        hosts=_strings(table, "host_api", HOST, bool(targets), problems),
        check=_grants(table, "check", problems),
        build=_grants(table, "build", problems),
        decision_records=_strings(table, "decision_records", PATH, False, problems),
        attribution_allowed=publication.get("attribution") == "allow",
        languages=load_languages(config, problems),
    )
    if problems:
        raise ComposeError(problems)
    return harness


def expand(rule: str, h: Harness) -> list[str]:
    """One copy of a templated rule per protected branch or host API name."""
    if "{branch}" in rule:
        return [rule.replace("{branch}", b) for b in h.branches]
    if "{host}" in rule:
        return [rule.replace("{host}", x) for x in h.hosts]
    return [rule]


def compose_claude(root: Path, h: Harness, problems: list[str]) -> Output:
    """Claude Code settings: owned permission lists and attribution; every other key is kept."""
    template = load_toml(TEMPLATES / "claude.toml")
    rules = RuleMap(f"{CLAUDE} permissions", problems)
    for decision in ("allow", "ask", "deny"):
        entries = [(r, decision) for rule in template["permissions"][decision] for r in expand(rule, h)]
        rules.add(f"core/harness/claude.toml {decision}", entries)
    for key, grants in (("check", h.check), ("build", h.build)):
        rules.add(f"[harness] {key}", ((f"Bash({' '.join(g)} *)", "allow") for g in grants))
    for lang in h.languages:
        rules.add(f"{lang.source} [shell] deny", ((f"Bash({g})", "deny") for g in lang.shell_deny))
        rules.add(f"{lang.source} [claude] deny", ((f"Bash({g})", "deny") for g in lang.claude_deny))
        rules.add(f"{lang.source} [claude] ask", ((f"Bash({g})", "ask") for g in lang.claude_ask))
    settings = read_json(root, CLAUDE, problems)
    if settings is None:
        settings = {}
    elif not isinstance(settings, dict) or not isinstance(settings.get("permissions", {}), dict):
        problems.append(f"{CLAUDE}: must be a JSON object whose permissions is an object")
        settings = {}
    permissions = dict(settings.get("permissions", {}))
    for decision in ("allow", "ask", "deny"):
        permissions[decision] = [r for r, d in rules.rules.items() if d == decision]
    settings = {**settings, "permissions": permissions}
    settings.pop("attribution", None)
    if not h.attribution_allowed:
        settings["attribution"] = template["attribution_off"]["attribution"]
    return Output(CLAUDE, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def check_opencode_sources(root: Path, problems: list[str]) -> None:
    """Refuse a hand-set agent permission, an unparseable config, or a foreign key in the owned file."""
    for name in ("opencode.json", "opencode.jsonc", ".opencode/opencode.jsonc"):
        config = read_json(root, name, problems, jsonc=True)
        if config is None:
            continue
        agents = config.get("agent", {}) if isinstance(config, dict) else None
        if not isinstance(agents, dict):
            problems.append(f"{name}: must be an object whose agent is an object")
            continue
        for role, spec in agents.items():
            if isinstance(spec, dict) and "permission" in spec:
                problems.append(f"{name}: agent.{role}.permission is hand-set; grant through [harness] in {CONFIG}")
    for folder in (".opencode/agents", ".opencode/agent"):
        for path in sorted((root / folder).glob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, ValueError) as e:
                problems.append(f"{path.relative_to(root)}: cannot read: {e}")
                continue
            front = text.split("\n---", 1)[0] if text.startswith("---") else ""
            if re.search(r"^permission\s*:", front, re.M):
                problems.append(f"{path.relative_to(root)}: permission is hand-set; grant through [harness] in {CONFIG}")
    if (root / OPENCODE).exists():
        owned = read_json(root, OPENCODE, problems)
        agents = owned.get("agent", {}) if isinstance(owned, dict) else None
        if not (isinstance(agents, dict) and set(owned) <= {"$schema", "agent"}
                and all(isinstance(v, dict) and set(v) <= {"permission"} for v in agents.values())):
            problems.append(f"{OPENCODE}: holds content the composer does not own; move it to opencode.jsonc")


def compose_opencode(root: Path, h: Harness, problems: list[str]) -> Output:
    """OpenCode agent permission maps in the order the module docstring gives."""
    check_opencode_sources(root, problems)
    roles = load_toml(TEMPLATES / "roles.toml")["roles"]
    t = load_toml(TEMPLATES / "opencode.toml")
    src = "core/harness/opencode.toml"
    secrets = t["secrets"]["paths"]
    agents = {}
    for role, spec in roles.items():
        where = f"{OPENCODE} agent.{role}"
        edit = RuleMap(f"{where} edit", problems)
        edit.add(f"{src} edit.{spec['edit']}", t["edit"][spec["edit"]].items())
        if spec.get("decision_records"):
            edit.add("[harness] decision_records", ((p, "allow") for p in h.decision_records))
        edit.add(f"{src} secrets", ((p, "deny") for p in secrets))
        permission: dict = {"edit": edit.rules}
        shell = spec["shell"]
        if shell == "none":
            permission["bash"] = "deny"
        else:
            bash = RuleMap(f"{where} bash", problems)
            bash.add(f"{src} shell", [("*", t["shell"][f"{shell}_default"])])
            bash.add(f"{src} shell.read", ((p, "allow") for p in t["shell"]["read"]))
            if shell == "publisher":
                bash.add(f"{src} shell.publish", ((p, "allow") for p in t["shell"]["publish"]))
            bash.add("[harness] check", ((" ".join(g) + " *", "allow") for g in h.check))
            if shell == "publisher":
                bash.add("[harness] build", ((" ".join(g) + " *", "allow") for g in h.build))
            for lang in h.languages:
                bash.add(f"{lang.source} [opencode.tail]",
                         ((g, "deny" if shell == "reader" else a) for g, a in lang.opencode_tail))
                bash.add(f"{lang.source} [shell] deny", ((g, "deny") for g in lang.shell_deny))
            bash.add(f"{src} tail", ((r, a) for k, a in t["tail"].items() for r in expand(k, h)))
            if shell == "reader":
                bash.add(f"{src} reader_tail", t["reader_tail"].items())
                for lang in h.languages:
                    bash.add(f"{lang.source} [opencode] reader_deny", ((g, "deny") for g in lang.opencode_reader_deny))
            permission["bash"] = bash.rules
        permission["read"] = {p: "deny" for p in secrets}
        agents[role] = {"permission": permission}
    return Output(OPENCODE, json.dumps({"$schema": SCHEMA, "agent": agents}, indent=2, ensure_ascii=False) + "\n")


def compose_codex(h: Harness) -> Output:
    """Codex rules: the shared forbidden rules with the protected branches filled in, then each language's rules."""
    text = (TEMPLATES / "codex.rules").read_text(encoding="utf-8")
    sources = "core/harness/codex.rules"
    for lang in h.languages:
        path = LANGUAGES / lang.name / "codex.rules"
        if path.is_file():
            try:
                text += "\n" + path.read_text(encoding="utf-8")
            except (OSError, ValueError) as e:
                raise ComposeError([f"{path}: {e}"]) from e
            sources += f", core/languages/{lang.name}/codex.rules"
    header = (f"# Generated by agentic-config scripts/compose_harness.py from {sources}"
              f" and [harness] in {CONFIG}. Do not edit; run the composer.\n")
    return Output(CODEX, header + text.replace("{branches}", ", ".join(json.dumps(b) for b in h.branches)))


def compose(root: Path, h: Harness) -> list[Output]:
    """Every output for the listed targets, built in memory; any problem raises ComposeError."""
    problems: list[str] = []
    outputs = []
    try:
        if "claude" in h.targets:
            outputs.append(compose_claude(root, h, problems))
        if "opencode" in h.targets:
            outputs.append(compose_opencode(root, h, problems))
        if "codex" in h.targets:
            outputs.append(compose_codex(h))
    except KeyError as e:
        problems.append(f"core/harness template: missing entry {e}")
    if problems:
        raise ComposeError(problems)
    return outputs


def drifted(root: Path, outputs: list[Output]) -> list[Output]:
    """Outputs that differ from disk; an output path that cannot be read as a file is a ComposeError."""
    try:
        return [o for o in outputs
                if not (root / o.path).exists() or (root / o.path).read_text(encoding="utf-8") != o.text]
    except (OSError, ValueError) as e:
        raise ComposeError([f"cannot read an output: {e}"]) from e


def write_all(root: Path, outputs: list[Output]) -> None:
    """Write every output to a sibling temp file, then replace them all; an OSError is a ComposeError."""
    temps: list[tuple[Path, Path]] = []
    try:
        for o in outputs:
            path = root / o.path
            temps.append((path.with_name(f".{path.name}.compose-tmp"), path))
            path.parent.mkdir(parents=True, exist_ok=True)
            temps[-1][0].write_text(o.text, encoding="utf-8")
        for temp, path in temps:
            temp.replace(path)
    except OSError as e:
        for temp, _ in temps:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)
        raise ComposeError([f"{o.path}: cannot write: {e}"]) from e


def main(argv: list[str] | None = None) -> int:
    """Compose, or with --check report drift; see the module docstring for exit codes."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--check", action="store_true", help="report drift and write nothing")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        harness = load_harness(root)
        if harness is None:
            print(f"compose_harness: no [harness] table in {CONFIG}; nothing to do")
            return 0
        outputs = compose(root, harness)
        drift = drifted(root, outputs)
        if not args.check:
            write_all(root, drift)
    except ComposeError as e:
        for problem in e.args[0]:
            print(f"error: {problem}", file=sys.stderr)
        return 2
    if args.check:
        for o in drift:
            print(f"drift: {o.path}; run scripts/compose_harness.py", file=sys.stderr)
        print(f"compose_harness: {len(outputs)} files,", f"{len(drift)} drifted" if drift else "in sync")
        return 1 if drift else 0
    print(f"compose_harness: {len(outputs)} files, {len(drift)} written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
