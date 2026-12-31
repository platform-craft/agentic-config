"""Compose the shared harness templates in core/harness/ with a repository's [harness] grants into its harness files.

Usage: python3 <agentic-config>/scripts/compose_harness.py [--root <repo>] [--check]

The consumer's tracked .agentic/agentic.toml holds the [harness] table; the composer reads no local overlay.
Every tree with a [harness] table, this script's own repository included, also gets .claude/agents/<role>.md: one per
wrapper in this repository's .claude/agents/ except principal and director, with each subagent's `mcp__<server>__*`
tools set from [harness.mcp_grants]. Every tree but the composer's own gets each backticked `core/` path rewritten
to `.agentic/upstream/core/`. When the tree has .agentic/upstream, it must resolve to this script's own
tree. The wrapper stage runs with or without a [harness] table.
With "opencode" in targets, the composer also writes .opencode/agents/<role>.md: front matter with only
description and mode: subagent, the generated marker as the first body line, and the body of the matching
.claude/agents wrapper with the same core/ rewrite. The composed set is the wrappers in .claude/agents/
minus the unwrapped principal and director and minus the supervisor roles of core/harness/roles.toml,
director and watchdog: a supervisor is a primary or a supervised process, never a dispatched subagent,
and the principal is wired by default_agent. Both a normal run and --check refuse a same-named file
without the marker, a symlink in the output path, and a non-regular file.
An agent file in .opencode/agents that hand-sets permission, tools, or an MCP server is refused.
Exit 0: files written or already in sync, or nothing to do (no [harness] table, and root is this script's own
repository or its .agentic/upstream resolves to a different tree).
Exit 1: --check found drift; nothing written.
Exit 2: an error; every error is printed. A composing error writes nothing. A failed write can leave some outputs
replaced; the error lists them, and a rerun reconciles.

Order of one OpenCode role map. OpenCode uses the last matching rule, so the order is the contract:

    bash map
      1 "*" default: publisher "ask", reader "deny"; supervisor: the default of its [supervisor] entry
        then [autonomous.head]                 autonomous publisher and director only
      2 shared read allows                     not supervisor, which gets its [supervisor] allow list instead
      3 publisher allows                       publisher only
      4 project check, then project build      build for publisher only; supervisor gets neither grant
      5 per language in `languages` order: [opencode.tail], then [shell] deny; a reader gets the tail as deny
      6 shared tail, {branch} and {host} expanded; a deny-default supervisor gets the deny rules only
      7 reader tail                            reader only, after the shared tail
      8 per language: [opencode] reader_deny   reader only
      9 [autonomous.tail]                      autonomous publisher and director only
     10 supervisor tail                        supervisor only, after the shared tail
    edit map
      1 edit mode from roles.toml
      2 decision_records allows                architect only
      3 shared_dirs edit: deny for every role (write = false), "ask" modes allow (write = true)
      4 [autonomous] edit_deny, deny           autonomous publisher and director only
      5 secret paths, deny
    read map
      1 secret paths, deny                     appended after the global read map
    role map, after every rule above
      last: one `<server>_*` key per declared MCP server: "allow" when [harness.mcp_grants] lists the role, else "deny",
            and after each such allow key one `<server>_<tool>` key set to "deny" per [harness.mcp_denies] tool of that
            server, in configuration order. OpenCode takes the last matching rule, so the deny wins over the allow
            then one `<alias>_*` key per [harness.opencode_mcp_aliases] name, with the action of its server, and the
            same per-tool denies after it. An alias is another name under which OpenCode registers that server. It
            changes no Claude Code or Codex output

A role of class "none" gets "bash": "deny". The reader tail comes after the shared tail, so the tail's --amend
ask cannot loosen a reader deny. A language comes after the project grants and before the shared tail, so a
language ask cannot loosen a shared deny; its [shell] deny comes after its own asks. A reader map gets every
[opencode.tail] entry as deny, so a language ask never reaches a reader. A supervisor role gets the default and
the allow list of its [supervisor] entry instead of the shared read allows and the [harness] grants, then
[supervisor_tail] after the shared tail, and "webfetch" and "websearch" set to "deny"; a supervisor role with no
[supervisor] entry is a missing-entry error. A supervisor role whose default is deny gets the shared tail's deny
rules only, so the tail's --amend ask cannot lift its deny; the ask stays in the ask-default supervisor map.

Autonomous mode (optional). [harness] autonomous = true composes OpenCode maps that never prompt; the default is
false. It changes no Claude Code or Codex output. Publisher roles and the director, the roles whose shell default is
"ask", get: bash "*" allow; edit-mode asks as allow; [autonomous.head], [autonomous.tail] and [autonomous] edit_deny
from core/harness/opencode.toml; "doom_loop" deny; and "external_directory" as "allow" for the director, or "*" deny
plus the shared_dirs allows for a publisher. That map covers the file tools, cd and the working directory, not other
shell arguments. A publisher pushes only as git push -u origin <branch>, and the director does not push. Every "ask" left in any bash map becomes "deny", a reader or watchdog map
included. Reader, watchdog and "none" roles otherwise keep their maps.

A language file core/languages/<lang>/harness.toml holds only denies and asks, as shell globs that both harnesses
read the same way: [shell] deny for both, [claude] deny and ask, [opencode.tail] and [opencode] reader_deny.
Claude Code gets each as Bash(<glob>). core/languages/<lang>/codex.rules is appended to the Codex file and holds
forbidden and prompt rules. A language with neither file adds nothing. A languages entry needs
core/languages/<lang>.md.

A key that two sources produce in one map is an error. Python dicts and the OpenCode deep merge keep a key's first
position, so a duplicate would move a deny before later allows. Claude Code checks deny, then ask, then allow, so
order does not matter there; a project grant equal to a shared entry is still an error.

Accepted limits of this stopgap; branch protection on the host and the watchdog stay the real limits:
- A check grant runs repository code, so a reader runs code it wrote in its iteration directory. Readers still
  cannot stage, commit or push through the shell rules.
- git commit --file can put a secret file into a commit message.
- Bundled short flags such as git commit -nm skip hooks; the watchdog stops them once it is wired.
- Agent front matter that is not plain block style and mentions permission, tools, or a declared server name is
  refused. The scan matches literal text, so an escaped key can go undetected. A broad decision_records pattern can lift the
  architect's worktree edit deny; an OpenCode "always" reply overrides a deny for the session.
- Language denies match raw text: shell quoting such as ./gradlew 'wrapper' passes them, as it passes the shared
  secret denies.
- Supervisor allows match raw text, so an injected middle segment can match a prefix allow such as the watchdog's
  PYTHONPATH=* monitor pattern; [supervisor_tail] denies the known `python3 -c` and leading-`-`-flag injections.
- A shared_dirs Edit deny covers the file tools, not the shell: a role with a shell can still write into a
  read-only shared directory, as it can past the named secret denies. The watchdog's outside-write check and
  branch protection stay the real limits.
- Claude Code's one permission set gives a write = true Edit allow to every agent, while the OpenCode edit
  allow reaches only the ask-mode roles.
- Autonomous mode is a deny list over raw command text. It is an accident guard, not a security boundary: sh -c,
  python3 -c, quoting and scripts pass it, and no OS isolation exists. A shell also writes past the edit denies.
  The gitea MCP grant includes merge, because the named file-writing tools are denied by [harness.mcp_denies] and
  merge is not. Host branch protection on a protected branch is the real merge gate.
- OpenCode reads a backslash as "/", so no OpenCode rule can match one: a shell escape in a branch name can spell a
  protected branch past the push denies.
- An opened role can drive other herdr panes and sessions, including answering their prompts. Only role text
  forbids it.
- An autonomous publisher or director raises no shell or edit prompt, so the watch runner gets none to judge:
  BASE_FORBIDDEN does not see those commands.

Shared directories (optional). [harness.shared_dirs] lists directories outside the repository as tables with path,
read and write. A path is absolute or starts with ~/, and holds no .. and no glob characters; read = false grants
nothing, and write = true needs read = true. Claude Code gets one Read allow (read = true) and one Edit rule per
entry, deny for write = false and allow for write = true, and permissions.additionalDirectories holds the raw paths
of the entries that read. A Read rule covers every file-reading tool and an Edit rule every file-editing tool, so
the composer emits no Write, Glob or Grep rule. OpenCode gets a per-role external_directory allow per entry that
reads, and an edit entry at position 3: deny for every role when write = false, allow only for the roles whose edit
mode is ask when write = true. Codex stays unchanged: its rules file holds command rules only, and a file-path
grant is not expressible there.

OpenCode cost tiers (optional). core/harness/tiers.toml names the tiers, the auto-router shape and the default
role map; [harness.tiers.<name>] names each tier's models, price ceiling, context limit and as_of date, and
[harness.tier_roles] overrides the map. The composer writes provider.openrouter.models.tier-<name> and
agent.<role>.model for each role whose tier is not "none". A role model or tier set in another OpenCode file is
an error. A tier whose as_of is older than max_age_days prints a warning; it is not an error. OpenRouter refuses
a request that no allowed model can serve under the ceiling (404), so a stale list fails rather than spends.
Following core/flow/models-per-role.md, security-reviewer, architect-reviewer and review-defender cannot use the
cheapest tier, and performance-reviewer uses the tier of security-reviewer when both have one. An allowed_models
entry names a literal provider before its /; a wildcard there would reach most of the pool.

Antigravity (optional). One rules file: core/harness/antigravity.md rendered to .agents/rules/agentic-flow.md, an
always_on rule pointing at the shared FLOW, role briefs, and profile, with the protected branches, host_api hosts,
and multi-model delegation rules as instruction lines, plus .agents/agents/<role>.md subagent wrappers with
model assignments from core/harness/antigravity.toml and tool/shell policies from core/harness/roles.toml.
Antigravity documents no repository-readable command permission file
(https://antigravity.google/docs/customization-discovery), so check, build, decision_records and shared_dirs grants
add nothing there, the branch and host lines are instructions rather than enforcement, and per-role command maps
are a documented gap (docs/usage.md "Antigravity"). Workflows are deprecated, so no workflow file is written.
"""
import argparse
import contextlib
import json
import math
import os
import re
import sys
import tempfile
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, cast, overload

UMASK = os.umask(0)  # read once; os.umask can only be read by setting it
os.umask(UMASK)
TEMPLATES = Path(__file__).resolve().parents[1] / "core" / "harness"
LANGUAGES = TEMPLATES.parent / "languages"
LANGUAGE = re.compile(r"[a-z][a-z0-9-]*")
FRAGMENT_KEYS = {"shell": ("deny",), "claude": ("deny", "ask"), "opencode": ("reader_deny", "tail")}
CONFIG = ".agentic/agentic.toml"
ACTIVATION = ".agentic/upstream"
AGENTS_DIR = ".claude/agents"
UPSTREAM_AGENTS = Path(__file__).resolve().parents[1] / AGENTS_DIR
UNWRAPPED = ("principal", "director")  # same set as UNWRAPPED in scripts/check_references.py (frozen)
CORE_REF = re.compile(r"`(core/[^`]*)`")
CLAUDE = ".claude/settings.json"
OPENCODE = ".opencode/opencode.json"
CODEX = ".codex/rules/agentic.rules"
CODEX_AGENTS = ".codex/agents"
CODEX_MARKER = "# Generated by agentic-config scripts/compose_harness.py. Do not edit."
OPENCODE_AGENTS = ".opencode/agents"
OPENCODE_MARKER = "<!-- Generated by agentic-config scripts/compose_harness.py. Do not edit. -->"
ANTIGRAVITY = ".agents/rules/agentic-flow.md"
ANTIGRAVITY_AGENTS = ".agents/agents"
TARGETS = ("claude", "opencode", "codex", "antigravity")
KEYS = ("targets", "protected_branches", "host_api", "check", "build", "decision_records", "shared_dirs", "tiers",
        "tier_roles", "mcp_servers", "mcp_grants", "mcp_denies", "opencode_mcp_aliases",
        "autonomous")
TOKEN = re.compile(r"[A-Za-z0-9._/:=@+-]+")
RUNNERS = ("sh", "bash", "zsh", "dash", "fish", "env", "xargs", "eval", "sudo", "node")  # run any command given
HOST = re.compile(r"[A-Za-z0-9.-]+")
PATH = re.compile(r"[A-Za-z0-9._/*-]+")
MCP_SERVER = re.compile(r"[A-Za-z0-9._-]+")
MCP_TOOL = re.compile(r"[a-z][a-z0-9_]*")
JSONC_COMMENT = re.compile(r'("(?:[^"\\]|\\.)*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
JSONC_TRAILING_COMMA = re.compile(r'("(?:[^"\\]|\\.)*")|,(\s*[}\]])')
SCHEMA = "https://opencode.ai/config.json"
TIER_KEYS = ("as_of", "allowed_models", "max_price", "limit")
GATES = ("security-reviewer", "architect-reviewer", "review-defender")  # core/flow/models-per-role.md
SAME_TIER = ("performance-reviewer", "security-reviewer")
PRICES = "https://openrouter.ai/api/v1/models"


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
class SharedDir:
    """One [harness] shared_dirs entry: a directory outside the repository with its read and write flags."""

    path: str
    read: bool
    write: bool


@dataclass(frozen=True)
class Tier:
    """One repository tier: an Auto Router alias limited to allowed_models under a price ceiling, checked on as_of."""

    name: str
    as_of: date
    allowed_models: tuple[str, ...]
    prompt: float
    completion: float
    context: int
    output: int


@dataclass(frozen=True)
class Tiers:
    """The defined tiers in tiers.toml order, the role-to-tier map without "none" roles, and the shared alias shape."""

    defined: tuple[Tier, ...]
    roles: tuple[tuple[str, str], ...]
    router: str
    plugin: str
    max_age_days: int


@dataclass(frozen=True)
class Harness:
    """The validated [harness] table and the attribution setting from the tracked agentic.toml."""

    targets: tuple[str, ...]
    branches: tuple[str, ...]
    hosts: tuple[str, ...]
    check: tuple[tuple[str, ...], ...]
    build: tuple[tuple[str, ...], ...]
    decision_records: tuple[str, ...]
    shared: tuple[SharedDir, ...]
    attribution_allowed: bool
    languages: tuple[Language, ...]
    tiers: Tiers | None
    mcp_servers: tuple[str, ...]
    mcp_grants: tuple[tuple[str, tuple[str, ...]], ...]
    mcp_denies: tuple[tuple[str, tuple[str, ...]], ...]  # (server, tool names)
    opencode_mcp_aliases: tuple[tuple[str, str], ...]  # (alias, declared server)
    autonomous: bool


@dataclass(frozen=True)
class Output:
    """One composed file: its path relative to the repository root and its full text."""

    path: str
    text: str


class RuleMap:
    """An ordered rule map that refuses a key two sources produce."""

    def __init__(self, where: str, problems: list[str]) -> None:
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
        data: object = json.loads(strip_jsonc(text) if jsonc else text)
    except (OSError, ValueError) as e:
        problems.append(f"{name}: cannot read: {e}")
        return None
    else:
        return data


def load_toml(path: Path) -> dict[str, Any]:
    """Parse a TOML file; an unreadable or invalid file is a ComposeError."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ComposeError([f"{path}: {e}"]) from e


def _strings(table: dict[str, Any], key: str, pattern: re.Pattern[str], required: bool, problems: list[str]) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        problems.append(f"[harness] {key}: must be a list of strings")
        return ()
    if required and not value:
        problems.append(f"[harness] {key}: missing or empty")
    problems.extend(f"[harness] {key}: bad value {v!r}" for v in value if not pattern.fullmatch(v))
    return tuple(value)


GRANT_MIN_TOKENS = 2  # a grant needs a program token and at least one argument token
MODULE_GRANT_MIN_TOKENS = 3  # `python -m` needs the module name after the flag


def _grants(table: dict[str, Any], key: str, problems: list[str]) -> tuple[tuple[str, ...], ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(g, list) and g for g in value):
        problems.append(f"[harness] {key}: must be a list of non-empty token lists")
        return ()
    for grant in value:
        problems.extend(f"[harness] {key}: bad token {token!r}" for token in grant
                        if not isinstance(token, str) or not TOKEN.fullmatch(token))
        python = len(grant) > 1 and re.fullmatch(r"python[0-9.]*", str(grant[0]))
        inline = python and str(grant[1]).startswith("-") and (grant[1] != "-m" or len(grant) < MODULE_GRANT_MIN_TOKENS)
        if len(grant) < GRANT_MIN_TOKENS or grant[0] in RUNNERS or inline:
            problems.append(f"[harness] {key}: {grant} needs two tokens, no shell or wrapper, and no inline code")
    return tuple(tuple(g) for g in value)


SHARED_KEYS = ("path", "read", "write")


def _shared(table: dict[str, Any], problems: list[str]) -> tuple[SharedDir, ...]:
    """[harness] shared_dirs: a list of tables with exactly path, read and write; each entry is checked by entry."""
    value = table.get("shared_dirs", [])
    if not isinstance(value, list) or not all(isinstance(e, dict) for e in value):
        problems.append("[harness] shared_dirs: must be a list of tables")
        return ()
    return tuple(_shared_entry(f"[harness] shared_dirs[{i}]", e, problems) for i, e in enumerate(value))


def _shared_path(where: str, path: object, problems: list[str]) -> None:
    """Path errors of one shared_dirs entry: a string, absolute or starting with ~/, with no .. and no glob character."""
    if not isinstance(path, str):
        problems.append(f"{where} path: must be a string")
        return
    if not path.startswith(("/", "~/")):
        problems.append(f"{where} path: must be absolute or start with ~/")
    if ".." in path:
        problems.append(f"{where} path: must not contain ..")
    if any(c in path for c in "*?["):
        problems.append(f"{where} path: must not contain *, ? or [")


def _shared_entry(where: str, entry: dict[str, Any], problems: list[str]) -> SharedDir:
    """One shared_dirs table: unknown keys, the path check, and booleans with write = true needing read = true."""
    problems.extend(f"{where} unknown key {k!r}" for k in entry if k not in SHARED_KEYS)
    path = entry.get("path")
    _shared_path(where, path, problems)
    read, write = entry.get("read"), entry.get("write")
    if type(read) is not bool:
        problems.append(f"{where} read: must be a boolean")
    if type(write) is not bool:
        problems.append(f"{where} write: must be a boolean")
    if write is True and read is not True:
        problems.append(f"{where} write = true needs read = true")
    return SharedDir(str(path), read is True, write is True)


def load_language(name: str, problems: list[str]) -> Language:
    """Shape-check one language's harness.toml: known tables and keys, non-empty globs, a tail of deny or ask."""
    lang = Language(name)
    path = LANGUAGES / name / "harness.toml"
    fields: dict[str, Any] = {}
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


def load_languages(config: dict[str, Any], problems: list[str]) -> tuple[Language, ...]:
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


@overload
def _positive(spec: dict[str, Any], key: str, fields: tuple[str, str], integer: Literal[True], where: str,
              problems: list[str]) -> tuple[int, int]: ...
@overload
def _positive(spec: dict[str, Any], key: str, fields: tuple[str, str], integer: Literal[False], where: str,
              problems: list[str]) -> tuple[float, float]: ...
def _positive(spec: dict[str, Any], key: str, fields: tuple[str, str], integer: bool, where: str,
              problems: list[str]) -> tuple[int, int] | tuple[float, float]:
    """The two named positive numbers of one tier table, or zeros and a problem."""
    value = spec.get(key)
    kinds = int if integer else (int, float)
    if not (isinstance(value, dict) and set(value) == set(fields) and all(
            isinstance(value[f], kinds) and not isinstance(value[f], bool) and math.isfinite(value[f]) and value[f] > 0
            for f in fields)):
        kind = "integer" if integer else "number"
        problems.append(f"{where} {key}: must set exactly {fields[0]} and {fields[1]}, each a positive {kind}")
        return 0, 0
    return value[fields[0]], value[fields[1]]


def load_tier(name: str, spec: object, names: list[str], today: date, problems: list[str]) -> Tier | None:
    """Validate one [harness.tiers.<name>] table; None when it has a problem."""
    where = f"[harness.tiers.{name}]"
    if name not in names:
        problems.append(f"{where}: unknown tier; tiers are {', '.join(names)}")
        return None
    if not isinstance(spec, dict):
        problems.append(f"{where}: must be a table")
        return None
    before = len(problems)
    problems.extend(f"{where} unknown key {k!r}" for k in spec if k not in TIER_KEYS)
    as_of = spec.get("as_of")
    if type(as_of) is not date or as_of > today:
        problems.append(f"{where} as_of: must be a TOML date such as 2026-11-23, no later than today")
    models = spec.get("allowed_models")
    if not (isinstance(models, list) and models and all(isinstance(m, str) and "/" in m for m in models)):
        problems.append(f"{where} allowed_models: must be a non-empty list of provider/model ids or patterns")
        models = []
    problems.extend(f"{where} allowed_models: duplicate {m!r}" for m in dict.fromkeys(models) if models.count(m) > 1)
    problems.extend(f"{where} allowed_models: {m!r} needs a literal provider before the /, such as anthropic/*"
                    for m in models if not m.split("/", 1)[0] or "*" in m.split("/", 1)[0])
    prompt, completion = _positive(spec, "max_price", ("prompt", "completion"), False, where, problems)
    context, output = _positive(spec, "limit", ("context", "output"), True, where, problems)
    if len(problems) > before:
        return None
    # the guard above reported every non-date `as_of` and returned, so the value is a date here;
    # `cast` states that for mypy and changes nothing at runtime (it returns its second argument)
    return Tier(name, cast("date", as_of), tuple(models), prompt, completion, context, output)


def _tier_template(problems: list[str]) -> tuple[list[str], dict[str, Any], dict[str, Any], tuple[Any, ...]] | None:
    """The shared tier template: tier names, default role tiers, known roles, and the router shape to export."""
    shared = load_toml(TEMPLATES / "tiers.toml")
    try:
        roles = load_toml(TEMPLATES / "roles.toml")["roles"]
        names, defaults, router = shared["tiers"]["names"], shared["roles"], shared["router"]
        shape = (router["id"], router["plugin"], shared["max_age_days"])
    except KeyError as e:
        problems.append(f"core/harness template: missing entry {e}")
        return None
    return names, defaults, roles, shape


def _role_tiers(overrides: dict[str, Any], defaults: dict[str, Any], roles: dict[str, Any],
                names: list[str], problems: list[str]) -> dict[str, str]:
    """The tier of every role: the template default, replaced by each valid [harness.tier_roles] entry."""
    effective = dict(defaults)
    for role, name in overrides.items():
        if role not in roles:
            problems.append(f"[harness.tier_roles] {role}: not a role in core/harness/roles.toml")
        elif name != "none" and name not in names:
            problems.append(f'[harness.tier_roles] {role}: {name!r} is not a tier or "none"')
        else:
            effective[role] = name
    return effective


def _mapped_roles(roles: dict[str, Any], effective: dict[str, str], tiers: dict[str, Any],
                  problems: list[str]) -> list[tuple[str, str]]:
    """(role, tier) for every role mapped to a tier; a role mapped to an undefined tier is a problem."""
    mapped = []
    for role in roles:
        name = effective.get(role, "none")
        if name == "none":
            continue
        if name not in tiers:
            problems.append(f"[harness.tier_roles] {role}: tier {name!r} is not defined in [harness.tiers]")
        mapped.append((role, name))
    return mapped


def _gate_role_problems(tiered: dict[str, str], names: list[str], problems: list[str]) -> None:
    """The [harness.tier_roles] rules the review gates and the paired reviewers must keep."""
    problems.extend(f"[harness.tier_roles] {g}: a review gate cannot use the cheapest tier {names[0]!r}"
                    for g in GATES if names and tiered.get(g) == names[0])
    role, other = SAME_TIER
    if role in tiered and other in tiered and tiered[role] != tiered[other]:
        problems.append(f"[harness.tier_roles] {role}: must use the tier of {other}, {tiered[other]!r}")


def load_tiers(table: dict[str, Any], targets: tuple[str, ...], today: date, problems: list[str]) -> Tiers | None:
    """Validate [harness.tiers] and [harness.tier_roles] against core/harness/tiers.toml; None when neither is set."""
    if "tiers" not in table and "tier_roles" not in table:
        return None
    if "opencode" not in targets:
        problems.append('[harness] tiers and tier_roles need "opencode" in targets')
    tiers, overrides = table.get("tiers", {}), table.get("tier_roles", {})
    if not isinstance(tiers, dict) or not isinstance(overrides, dict):
        problems.append("[harness] tiers and tier_roles must be tables")
        return None
    template = _tier_template(problems)
    if template is None:
        return None
    names, defaults, roles, shape = template
    if set(defaults) != set(roles):
        problems.append("core/harness/tiers.toml: [roles] must list the roles of core/harness/roles.toml")
    found = (load_tier(name, spec, names, today, problems) for name, spec in tiers.items())
    defined = sorted((t for t in found if t), key=lambda t: names.index(t.name))
    effective = _role_tiers(overrides, defaults, roles, names, problems)
    mapped = _mapped_roles(roles, effective, tiers, problems)
    _gate_role_problems(dict(mapped), names, problems)
    return Tiers(tuple(defined), tuple(mapped), *shape)


def stale_tiers(h: Harness, today: date) -> list[str]:
    """One warning per tier whose as_of is older than max_age_days; staleness never fails the run."""
    if h.tiers is None:
        return []
    return [f"warning: [harness.tiers.{t.name}] as_of {t.as_of} is {(today - t.as_of).days} days old;"
            f" re-check models and prices at {PRICES}"
            for t in h.tiers.defined if (today - t.as_of).days > h.tiers.max_age_days]


def _sanitized(name: str) -> str:
    """The OpenCode form of an MCP server name: characters outside [A-Za-z0-9_-] become `_`."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def _mcp_aliases(table: dict[str, Any], servers: tuple[str, ...], problems: list[str]) -> tuple[tuple[str, str], ...]:
    """(alias, server) for every valid [harness.opencode_mcp_aliases] name."""
    aliases = table.get("opencode_mcp_aliases", {})
    if not isinstance(aliases, dict):
        problems.append("[harness] opencode_mcp_aliases: must be a table")
        return ()
    result: list[tuple[str, str]] = []
    for server, value in aliases.items():
        if server not in servers:
            problems.append(f"[harness.opencode_mcp_aliases] {server}: undeclared server")
        if not (isinstance(value, list) and value
                and all(isinstance(v, str) and MCP_SERVER.fullmatch(v) for v in value)):
            problems.append(f"[harness.opencode_mcp_aliases] {server}: must be a non-empty list of server names")
            continue
        result.extend((alias, server) for alias in value)
    return tuple(result)


def _mcp_denies(table: dict[str, Any], servers: tuple[str, ...], aliases: tuple[tuple[str, str], ...],
                granted: set[str], problems: list[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """(server, tool names) for every valid [harness.mcp_denies] entry, keyed by the declared server name."""
    denies = table.get("mcp_denies", {})
    if not isinstance(denies, dict):
        problems.append("[harness] mcp_denies: must be a table")
        return ()
    by_alias = dict(aliases)
    result: list[tuple[str, tuple[str, ...]]] = []
    for server, value in denies.items():
        if server in by_alias:
            problems.append(f"[harness.mcp_denies] {server}: is an alias of {by_alias[server]}; name the declared server")
        elif server not in servers:
            problems.append(f"[harness.mcp_denies] {server}: undeclared server")
        if not (isinstance(value, list) and value and all(isinstance(t, str) for t in value)):
            problems.append(f"[harness.mcp_denies] {server}: must be a non-empty list of tool names")
            continue
        problems.extend(f"[harness.mcp_denies] {server}: bad tool name {t!r}" for t in value
                        if not MCP_TOOL.fullmatch(t))
        problems.extend(f"[harness.mcp_denies] {server}: duplicate tool {t!r}"
                        for t in dict.fromkeys(value) if value.count(t) > 1)
        if server not in granted:
            problems.append(f"[harness.mcp_denies] {server}: no [harness.mcp_grants] role holds it")
        result.append((server, tuple(value)))
    return tuple(result)


def _mcp(table: dict[str, Any], problems: list[str],
         ) -> tuple[tuple[str, ...], tuple[tuple[str, tuple[str, ...]], ...], tuple[tuple[str, str], ...],
                    tuple[tuple[str, tuple[str, ...]], ...]]:
    """Validate declared servers, OpenCode aliases, per-role grants and per-server tool denies before composing."""
    servers = _strings(table, "mcp_servers", MCP_SERVER, False, problems)
    aliases = _mcp_aliases(table, servers, problems)
    names = [_sanitized(name) for name in (*servers, *(alias for alias, _ in aliases))]
    if any(a == b or a.startswith(b + "_") or b.startswith(a + "_")
           for i, a in enumerate(names) for b in names[i + 1:]):
        problems.append("[harness] mcp_servers and opencode_mcp_aliases: duplicate or overlapping sanitized names")
    grants = table.get("mcp_grants", {})
    if not isinstance(grants, dict):
        problems.append("[harness] mcp_grants: must be a table")
        return servers, (), aliases, ()
    roles = load_toml(TEMPLATES / "roles.toml")["roles"] if grants else {}
    result = []
    for role, value in grants.items():
        if role not in roles:
            problems.append(f"[harness.mcp_grants] {role}: not a shared role")
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            problems.append(f"[harness.mcp_grants] {role}: must be a list of server names")
            continue
        if len(set(value)) != len(value) or any(v not in servers for v in value):
            problems.append(f"[harness.mcp_grants] {role}: duplicate or undeclared server")
        result.append((role, tuple(value)))
    granted = {server for _, role_servers in result for server in role_servers}
    denies = _mcp_denies(table, servers, aliases, granted, problems)
    return servers, tuple(result), aliases, denies


def load_harness(root: Path, today: date) -> Harness | None:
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
    servers, mcp_grants, mcp_aliases, mcp_denies = _mcp(table, problems)
    autonomous = table.get("autonomous", False)
    if type(autonomous) is not bool:
        problems.append("[harness] autonomous: must be a boolean")
    harness = Harness(
        targets=targets,
        branches=_strings(table, "protected_branches", TOKEN, bool(targets), problems),
        hosts=_strings(table, "host_api", HOST, bool(targets), problems),
        check=_grants(table, "check", problems),
        build=_grants(table, "build", problems),
        decision_records=_strings(table, "decision_records", PATH, False, problems),
        shared=_shared(table, problems),
        attribution_allowed=publication.get("attribution") == "allow",
        languages=load_languages(config, problems),
        tiers=load_tiers(table, targets, today, problems),
        mcp_servers=servers,
        mcp_grants=mcp_grants,
        mcp_denies=mcp_denies,
        opencode_mcp_aliases=mcp_aliases,
        autonomous=autonomous is True,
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
    for s in h.shared:
        pattern = ("//" + s.path[1:] if s.path.startswith("/") else s.path) + "/**"
        entries = [(f"Read({pattern})", "allow")] if s.read else []
        entries.append((f"Edit({pattern})", "allow" if s.write else "deny"))
        rules.add("[harness] shared_dirs", entries)
    settings = read_json(root, CLAUDE, problems)
    if settings is None:
        settings = {}
    elif not isinstance(settings, dict) or not isinstance(settings.get("permissions", {}), dict):
        problems.append(f"{CLAUDE}: must be a JSON object whose permissions is an object")
        settings = {}
    permissions = dict(settings.get("permissions", {}))
    for decision in ("allow", "ask", "deny"):
        permissions[decision] = [r for r, d in rules.rules.items() if d == decision]
    permissions.pop("additionalDirectories", None)
    if any(s.read for s in h.shared):
        permissions["additionalDirectories"] = [s.path for s in h.shared if s.read]
    settings = {**settings, "permissions": permissions}
    settings.pop("attribution", None)
    if not h.attribution_allowed:
        settings["attribution"] = template["attribution_off"]["attribution"]
    return Output(CLAUDE, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def _tier_keys(config: object) -> list[str]:
    """The tier-* keys under provider.openrouter.models of one OpenCode config."""
    node = config
    for key in ("provider", "openrouter", "models"):
        node = node.get(key) if isinstance(node, dict) else None
    return [k for k in node if k.startswith("tier-")] if isinstance(node, dict) else []


def _owned(config: object) -> bool:
    """Whether the owned file holds only what the composer writes: schema, tier models, role permission and model."""
    if not isinstance(config, dict) or not set(config) <= {"$schema", "provider", "agent"}:
        return False
    provider = config.get("provider", {"openrouter": {"models": {}}})
    openrouter = provider.get("openrouter") if isinstance(provider, dict) and list(provider) == ["openrouter"] else None
    models = openrouter.get("models") if isinstance(openrouter, dict) and list(openrouter) == ["models"] else None
    if not isinstance(models, dict) or not all(k.startswith("tier-") for k in models):
        return False
    agents = config.get("agent", {})
    return isinstance(agents, dict) and all(
        isinstance(v, dict) and set(v) <= {"permission", "model"}
        and str(v.get("model", "openrouter/tier-")).startswith("openrouter/tier-") for v in agents.values())


def _config_agent_problems(name: str, config: object, mapped: dict[str, str], roles: dict[str, Any],
                           problems: list[str]) -> None:
    """Report a hand-set permission on a core/harness/roles.toml role, or a hand-set tier role model,
    in the agent tables of one OpenCode config file."""
    if not isinstance(config, dict):
        problems.append(f"{name}: must be an object whose agent is an object")
        return
    for table in ("agent", "agents"):
        agents = config.get(table, {})
        if not isinstance(agents, dict):
            problems.append(f"{name}: must be an object whose {table} is an object")
            continue
        for role, spec in agents.items():
            if isinstance(spec, dict) and role in roles:
                problems.extend(f"{name}: {table}.{role}.{key} is hand-set; grant through [harness] in {CONFIG}"
                                for key in ("permission", "permissions", "tools") if key in spec)
            if isinstance(spec, dict) and "model" in spec and role in mapped:
                problems.append(f'{name}: {table}.{role}.model is hand-set over tier {mapped[role]!r};'
                                f' set {role} = "none" in [harness.tier_roles] to keep it')


def _front_name(front: str) -> tuple[str, bool]:
    """(name, provable) for one agent file: OpenCode parses front matter as YAML and takes `name` as the
    agent ID, so accept it as an identity only from one top-level line holding one inline scalar: a bare
    token, or one quote pair with no backslash inside. No line is provable-empty (path ID); a duplicate,
    trailing whitespace, comment, block scalar, continuation, or escape is ambiguous: the gate refuses."""
    lines = front.splitlines()
    found = [(i, m.group(1)) for i, line in enumerate(lines) if (m := re.match(r"name[ \t]*:[ \t]*(.*)$", line))]
    if len(found) != 1:  # zero lines: the path gives the ID; two: YAML rejects the mapping, so fail closed
        return "", not found
    i, value = found[0]
    if i + 1 < len(lines) and lines[i + 1][:1] in (" ", "\t"):  # block-scalar body or folded continuation
        return "", False
    if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" and value[0] not in value[1:-1]:
        return (value[1:-1], True) if "\\" not in value[1:-1] else ("", False)
    plain = value and not re.search(r"\s", value) and value[0] not in ">|[]{}*&!@`%#\"'"
    return (value, True) if plain else ("", False)


def _plain_block(front: str) -> bool:
    """True when front matter is provably plain block style: the first non-empty line sits at column 0
    and every non-empty line not starting with a space is a plain key. Other YAML shapes give False."""
    body = [line for line in front.splitlines() if line.strip()]
    return all(line[:1] == " " or re.match(r"[A-Za-z_][A-Za-z0-9_-]*:", line) for line in body) and (
        not body or body[0][:1] not in (" ", "\t"))


def _agent_file_problems(root: Path, path: Path, agent_id: str, mapped: dict[str, str], roles: dict[str, Any],
                         servers: tuple[str, ...], problems: list[str]) -> None:
    """Report a hand-set permission or tools block named by the agent ID or a provable front-matter `name`
    (an ambiguous name fails closed), non-plain front matter that mentions permission, tools, or a declared
    MCP server name (refused whatever the owner), or a hand-set tier model."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        problems.append(f"{path.relative_to(root)}: cannot read: {e}")
        return
    text = text.removeprefix("\ufeff")  # gray-matter strips a BOM, so a BOM file rebinds at runtime
    front = text[3:].split("\n---", 1)[0] if text.startswith("---") else ""
    if not _plain_block(front):  # quoted, explicit, flow, tab or indented-root YAML defeats both scans
        if "permission" in front:
            problems.append(f"{path.relative_to(root)}: permission is hand-set; grant through [harness] in {CONFIG}")
        elif "tools" in front or any(name in front for name in servers):
            problems.append(f"{path.relative_to(root)}: tools or MCP server is hand-set in non-plain front matter;"
                            f" grant through [harness.mcp_grants] in {CONFIG}")
    elif keys := re.findall(r"^(permissions?|tools)\s*:", front, re.MULTILINE):
        # The front-matter `name` is the agent ID: one equal to a role rebinds it; unprovable fails closed.
        name, provable = _front_name(front)
        if agent_id in roles or not provable or name in roles:
            if any(k.startswith("permission") for k in keys):
                problems.append(f"{path.relative_to(root)}: permission is hand-set; grant through [harness] in {CONFIG}")
            else:
                problems.append(f"{path.relative_to(root)}: tools or MCP server is hand-set;"
                                f" grant through [harness.mcp_grants] in {CONFIG}")
    if agent_id in mapped and re.search(r"^model\s*:", front, re.MULTILINE):
        problems.append(f'{path.relative_to(root)}: model is hand-set over tier {mapped[agent_id]!r};'
                        f' set {agent_id} = "none" in [harness.tier_roles] to keep it')


def _opencode_scan_error(root: Path, base: Path, directory: Path, error: OSError, problems: list[str]) -> None:
    if directory == base and isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return
    problems.append(f"{directory.relative_to(root)}: cannot scan: {error}")


def _opencode_agent_files(root: Path, folder: str, problems: list[str]) -> list[Path]:
    base = root / folder
    if base.is_symlink():
        problems.append(f"{base.relative_to(root)}: symlinks are refused")
        return []
    pending = [base]
    files: list[Path] = []
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                children = sorted(entries, key=lambda entry: entry.name)
        except OSError as e:
            _opencode_scan_error(root, base, directory, e, problems)
            continue
        directories: list[Path] = []
        for entry in children:
            path = Path(entry.path)
            try:
                is_symlink = entry.is_symlink()
                is_directory = entry.is_dir(follow_symlinks=False)
            except OSError as e:
                problems.append(f"{path.relative_to(root)}: cannot inspect: {e}")
                continue
            if is_symlink:
                problems.append(f"{path.relative_to(root)}: symlinks are refused")
                continue
            if is_directory:
                directories.append(path)
            elif entry.name.endswith(".md"):
                files.append(path)
        pending.extend(reversed(directories))
    return sorted(files)


def check_opencode_sources(root: Path, tiers: Tiers | None, servers: tuple[str, ...], problems: list[str]) -> None:
    """Refuse a hand-set permission or tier role model on a core/harness/roles.toml role, a hand-set tier
    table, an unparseable config, or a foreign owned-file key. A consumer-owned role owns its permission block."""
    if (root / ".opencode").is_symlink():
        problems.append(".opencode: symlinks are refused")
        return
    mapped = dict(tiers.roles) if tiers else {}
    roles = load_toml(TEMPLATES / "roles.toml")["roles"]  # the shared roles; a role absent here is consumer-owned
    for name in ("opencode.json", "opencode.jsonc", ".opencode/opencode.jsonc"):
        config = read_json(root, name, problems, jsonc=True)
        if config is None:
            continue
        if tiers:
            problems.extend(f"{name}: provider.openrouter.models.{k} is hand-set; define it in [harness.tiers]"
                            for k in _tier_keys(config))
        _config_agent_problems(name, config, mapped, roles, problems)
    for folder in (".opencode/agents", ".opencode/agent", ".opencode/mode", ".opencode/modes"):
        for path in _opencode_agent_files(root, folder, problems):
            agent_id = path.relative_to(root / folder).with_suffix("").as_posix()
            _agent_file_problems(root, path, agent_id, mapped, roles, servers, problems)
    if (root / OPENCODE).exists() and not _owned(read_json(root, OPENCODE, problems)):
        problems.append(f"{OPENCODE}: holds content the composer does not own; move it to opencode.jsonc")


def _shared_edit_entries(shared: tuple[SharedDir, ...], mode: str) -> tuple[tuple[str, str], ...]:
    """shared_dirs edit entries at position 3: deny for write = false; a write = true allow only for ask-mode roles."""
    return tuple((s.path + "/**", "allow" if s.write else "deny")
                 for s in shared if not (s.write and mode != "ask"))


def _apply_shared(permission: dict[str, object], shared: tuple[SharedDir, ...]) -> None:
    """OpenCode external_directory map for shared directories: an allow per entry that reads, absent when none."""
    external = {s.path + "/**": "allow" for s in shared if s.read}
    if external:
        permission["external_directory"] = external


def _unattended(role: str, shell: str, t: dict[str, Any], autonomous: bool) -> bool:
    """Whether autonomous mode opens this role: it has a shell whose default is "ask" without the mode."""
    if not autonomous or shell == "none":
        return False
    default: str = t["supervisor"][role]["default"] if shell == "supervisor" else t["shell"][f"{shell}_default"]
    return default == "ask"


def _replace_ask(rules: dict[str, str], action: str) -> dict[str, str]:
    """The same rules in the same order, with every "ask" replaced by action."""
    return {key: action if value == "ask" else value for key, value in rules.items()}


def _close_unattended(permission: dict[str, object], supervisor: bool) -> None:
    """Replace the prompts of OpenCode's own checks. external_directory covers the file tools, cd and the working
    directory only: a supervisor gets every path, a publisher its worktree and the shared directories. Other shell
    arguments reach any path. A repeated tool call stops instead of asking."""
    if supervisor:
        permission["external_directory"] = "allow"
    else:
        shared = cast("dict[str, str]", permission.get("external_directory", {}))
        permission["external_directory"] = {"*": "deny", **shared}
    permission["doom_loop"] = "deny"


def _bash_head(bash: RuleMap, role: str, shell: str, t: dict[str, Any], src: str, h: Harness) -> bool:
    """Emit the bash map head: a supervisor gets its [supervisor] default and allow list, every other role
    its shell-class default, read allows, and [harness] grants. An unattended role gets "allow" as its default.
    Return whether the template default is deny."""
    unattended = _unattended(role, shell, t, h.autonomous)
    # before every allow, so a later allow wins over it
    autonomous = tuple(t["autonomous"]["head"].items()) if unattended else ()
    if shell == "supervisor":
        entry = t["supervisor"][role]
        bash.add(f"{src} supervisor", [("*", "allow" if unattended else entry["default"])])
        bash.add(f"{src} autonomous.head", autonomous)
        bash.add(f"{src} supervisor.allow", ((p, "allow") for p in entry["allow"]))
        default: str = entry["default"]
        return default == "deny"
    bash.add(f"{src} shell", [("*", "allow" if unattended else t["shell"][f"{shell}_default"])])
    bash.add(f"{src} autonomous.head", autonomous)
    bash.add(f"{src} shell.read", ((p, "allow") for p in t["shell"]["read"]))
    if shell == "publisher":
        bash.add(f"{src} shell.publish", ((p, "allow") for p in t["shell"]["publish"]))
    bash.add("[harness] check", ((" ".join(g) + " *", "allow") for g in h.check))
    if shell == "publisher":
        bash.add("[harness] build", ((" ".join(g) + " *", "allow") for g in h.build))
    return False


def _supervisor_finish(bash: RuleMap, permission: dict[str, object], supervisor: bool, src: str,
                       t: dict[str, Any]) -> None:
    """Close a supervisor map: [supervisor_tail] last, then the web denies; bash.rules must stay live.
    No-op for other roles."""
    if not supervisor:
        return
    bash.add(f"{src} supervisor_tail", t["supervisor_tail"].items())
    permission["webfetch"] = "deny"
    permission["websearch"] = "deny"


def _edit_map(where: str, spec: dict[str, Any], unattended: bool, t: dict[str, Any], h: Harness,
              problems: list[str]) -> dict[str, str]:
    """One role's edit map in the order the module docstring gives."""
    src = "core/harness/opencode.toml"
    edit = RuleMap(f"{where} edit", problems)
    mode = t["edit"][spec["edit"]]
    edit.add(f"{src} edit.{spec['edit']}", (_replace_ask(mode, "allow") if unattended else mode).items())
    if spec.get("decision_records"):
        edit.add("[harness] decision_records", ((p, "allow") for p in h.decision_records))
    edit.add("[harness] shared_dirs", _shared_edit_entries(h.shared, spec["edit"]))
    if unattended:
        edit.add(f"{src} autonomous.edit_deny", ((p, "deny") for p in t["autonomous"]["edit_deny"]))
    edit.add(f"{src} secrets", ((p, "deny") for p in t["secrets"]["paths"]))
    return edit.rules


def _mcp_permission(h: Harness, role: str, mcp_names: tuple[tuple[str, str], ...]) -> list[tuple[str, str]]:
    """The MCP keys of one role map: the wildcard per name, and after an allow the named tool denies.
    OpenCode takes the last matching rule, so the denies win over the allow."""
    granted = dict(h.mcp_grants).get(role, ())
    denies = dict(h.mcp_denies)
    keys: list[tuple[str, str]] = []
    for name, server in mcp_names:
        action = "allow" if server in granted else "deny"
        keys.append((_sanitized(name) + "_*", action))
        if action == "allow":
            keys.extend((_sanitized(name) + "_" + tool, "deny") for tool in denies.get(server, ()))
    return keys


def compose_opencode(root: Path, h: Harness, problems: list[str]) -> Output:
    """OpenCode agent permission maps in the order the module docstring gives."""
    # (registered name, declared server): each server under its own name, then each alias
    mcp_names = (*((name, name) for name in h.mcp_servers), *h.opencode_mcp_aliases)
    check_opencode_sources(root, h.tiers, tuple(name for name, _ in mcp_names), problems)
    mapped = dict(h.tiers.roles) if h.tiers else {}
    roles = load_toml(TEMPLATES / "roles.toml")["roles"]
    t = load_toml(TEMPLATES / "opencode.toml")
    src = "core/harness/opencode.toml"
    secrets = t["secrets"]["paths"]
    agents: dict[str, dict[str, Any]] = {}
    for role, spec in roles.items():
        where = f"{OPENCODE} agent.{role}"
        shell = spec["shell"]
        unattended = _unattended(role, shell, t, h.autonomous)
        permission: dict[str, object] = {"edit": _edit_map(where, spec, unattended, t, h, problems)}
        supervisor = shell == "supervisor"
        if shell == "none":
            permission["bash"] = "deny"
        else:
            bash = RuleMap(f"{where} bash", problems)
            deny_default = _bash_head(bash, role, shell, t, src, h)
            for lang in h.languages:
                bash.add(f"{lang.source} [opencode.tail]",
                         ((g, "deny" if shell == "reader" else a) for g, a in lang.opencode_tail))
                bash.add(f"{lang.source} [shell] deny", ((g, "deny") for g in lang.shell_deny))
            bash.add(f"{src} tail", ((r, a) for k, a in t["tail"].items() for r in expand(k, h)
                                     if not deny_default or a == "deny"))
            if shell == "reader":
                bash.add(f"{src} reader_tail", t["reader_tail"].items())
                for lang in h.languages:
                    bash.add(f"{lang.source} [opencode] reader_deny", ((g, "deny") for g in lang.opencode_reader_deny))
            if unattended:
                bash.add(f"{src} autonomous.tail", t["autonomous"]["tail"].items())
            permission["bash"] = bash.rules
            _supervisor_finish(bash, permission, supervisor, src, t)
            if h.autonomous:
                permission["bash"] = _replace_ask(bash.rules, "deny")
        permission["read"] = dict.fromkeys(secrets, "deny")
        _apply_shared(permission, h.shared)
        if unattended:
            _close_unattended(permission, supervisor)
        mcp_keys = _mcp_permission(h, role, mcp_names)
        problems.extend(f"{where}: mcp key {key!r} collides with the existing permission key"
                        for key, _ in mcp_keys if key in permission)
        permission.update(mcp_keys)
        agents[role] = {"model": f"openrouter/tier-{mapped[role]}"} if role in mapped else {}
        agents[role]["permission"] = permission
    config: dict[str, object] = {"$schema": SCHEMA}
    if h.tiers and h.tiers.defined:
        config["provider"] = {"openrouter": {"models": tier_models(h.tiers)}}
    config["agent"] = agents
    return Output(OPENCODE, json.dumps(config, indent=2, ensure_ascii=False) + "\n")


def tier_models(tiers: Tiers) -> dict[str, Any]:
    """provider.openrouter.models entries: one capped Auto Router alias per defined tier, in tiers.toml order."""
    return {f"tier-{t.name}": {
        "id": tiers.router,
        "name": f"Tier: {t.name} (auto, capped; prices {t.as_of})",
        "limit": {"context": t.context, "output": t.output},
        "options": {
            "plugins": [{"id": tiers.plugin, "allowed_models": list(t.allowed_models)}],
            "provider": {"max_price": {"prompt": t.prompt, "completion": t.completion}},
        },
    } for t in tiers.defined}


def compose_codex(h: Harness) -> Output:
    """Codex rules: the shared forbidden rules with the protected branches filled in, then each language's rules."""
    path = TEMPLATES / "codex.rules"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        raise ComposeError([f"{path}: {e}"]) from e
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


def compose_antigravity(root: Path, h: Harness) -> Output:
    """Antigravity rules: the shared pointer rule with the protected branches and hosts filled in."""
    path = TEMPLATES / "antigravity.md"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        raise ComposeError([f"{path}: {e}"]) from e
    text = text.replace("{branches}", ", ".join(h.branches)).replace("{hosts}", ", ".join(h.hosts))
    activation = root / ACTIVATION
    # the compose_wrappers rewrite guard, cited to that function and duplicated here on purpose so its
    # output stage stays untouched: rewrite only for a consumer tree whose activation is absent or
    # resolves to this upstream
    if root != UPSTREAM_AGENTS.parents[1] and not (
        activation.exists() and (activation / AGENTS_DIR).resolve() != UPSTREAM_AGENTS
    ):
        text = CORE_REF.sub(r"`.agentic/upstream/\1`", text)
    return Output(ANTIGRAVITY, text)


def _front_description(front: str, source: Path) -> str:
    """The one plain description line of a wrapper front matter; a broken line is a ComposeError."""
    descriptions: list[str] = re.findall(r"^description[ \t]*:[ \t]*(.*)$", front, re.MULTILINE)
    if (len(descriptions) != 1 or not descriptions[0].strip()
            or descriptions[0][0] in "'\"|>" or " #" in descriptions[0]
            or re.search(r"^description[^\n]*\n[ \t]", front, re.MULTILINE)):
        raise ComposeError([f"{source}: description must be one plain line"])
    return descriptions[0]


def _codex_wrapper(source: Path, front: str, body: str) -> Output:
    fields = (("name", source.stem), ("description", _front_description(front, source)), ("developer_instructions", body))
    rendered = CODEX_MARKER + "\n" + "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
                                                for key, value in fields)
    return Output(f"{CODEX_AGENTS}/{source.stem}.toml", rendered)


def _opencode_wrapper(source: Path, description: str, body: str) -> Output:
    """One OpenCode role wrapper: description and mode: subagent in the front matter, the marker, the body."""
    text = (f"---\ndescription: {json.dumps(description, ensure_ascii=False)}\nmode: subagent\n---\n\n"
            f"{OPENCODE_MARKER}\n{body}")
    return Output(f"{OPENCODE_AGENTS}/{source.stem}.md", text)


def _targets(h: Harness | None) -> tuple[str, ...]:
    """The [harness] targets, empty when the tree has no table."""
    return h.targets if h else ()


def _opencode_outputs(source: Path, front: str, body: str, opencode: bool, supervisors: set[str]) -> list[Output]:
    """The OpenCode wrapper for one source, empty when the target is off or the role is a supervisor."""
    if not opencode or source.stem in supervisors:
        return []
    return [_opencode_wrapper(source, _front_description(front, source), body)]


def _antigravity_tools(role_spec: dict[str, Any]) -> tuple[list[str], str]:
    """Antigravity subagent tool list and commandExecutionPolicy from one roles.toml entry."""
    tools = ["read_file"]
    if role_spec.get("edit") == "allow":
        tools.append("edit_file")
    tools.append("write_file")
    if role_spec.get("shell") in ("publisher", "reader"):
        tools.append("run_command")
        policy = "sandbox"
    else:
        policy = "off"
    tools.append("send_message")
    return tools, policy


def _antigravity_wrapper(
    source: Path, description: str, body: str, role_spec: dict[str, Any], model: str,
) -> Output:
    """One Antigravity subagent wrapper: YAML front matter with model and tools, the marker, the body."""
    tools, policy = _antigravity_tools(role_spec)
    tools_yaml = "\n".join(f"  - {tool}" for tool in tools)
    text = (
        f"---\n"
        f"name: {source.stem}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        f"model: {json.dumps(model, ensure_ascii=False)}\n"
        f"subagent: true\n"
        f"mainAgent: false\n"
        f"tools:\n{tools_yaml}\n"
        f"commandExecutionPolicy: {policy}\n"
        f"---\n\n"
        f"{OPENCODE_MARKER}\n{body}"
    )
    return Output(f"{ANTIGRAVITY_AGENTS}/{source.stem}.md", text)


def _antigravity_spec(enabled: bool) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Role access classes and Antigravity model map when the antigravity target is enabled."""
    if not enabled:
        return None
    try:
        roles = load_toml(TEMPLATES / "roles.toml")["roles"]
        models = load_toml(TEMPLATES / "antigravity.toml")["models"]
    except KeyError as e:
        raise ComposeError([f"core/harness template: missing entry {e}"]) from e
    return roles, models


def _antigravity_outputs(
    source: Path, front: str, body: str, spec: tuple[dict[str, Any], dict[str, Any]] | None,
) -> list[Output]:
    """The Antigravity subagent wrapper for one source, empty when the target is off or the role is a supervisor."""
    if spec is None:
        return []
    roles, models = spec
    role_spec = roles.get(source.stem)
    if role_spec is None or role_spec.get("shell") == "supervisor":
        return []
    model = models.get(source.stem)
    if not isinstance(model, str) or not model:
        raise ComposeError([f"core/harness/antigravity.toml: missing model for {source.stem}"])
    return [_antigravity_wrapper(source, _front_description(front, source), body, role_spec, model)]


def _supervisor_roles() -> set[str]:
    """The supervisor roles in core/harness/roles.toml: a supervisor is a primary or a supervised
    process, never a dispatched subagent."""
    try:
        roles = load_toml(TEMPLATES / "roles.toml")["roles"]
    except KeyError as e:
        raise ComposeError([f"core/harness template: missing entry {e}"]) from e
    return {role for role, spec in roles.items() if spec.get("shell") == "supervisor"}


def compose_wrappers(root: Path, h: Harness | None) -> list[Output]:
    """Role wrappers with the target repository's MCP grants; skip an unrelated upstream."""
    own = root == UPSTREAM_AGENTS.parents[1]
    if own and h is None:
        return []
    activation = root / ACTIVATION
    # only this script's own tree can install wrappers; a dangling link names no upstream
    if not own and activation.exists() and (activation / AGENTS_DIR).resolve() != UPSTREAM_AGENTS:
        return []
    opencode = "opencode" in _targets(h)
    # this table is read here only when the tree targets OpenCode, so a codex-only run fails on its own missing template as before
    supervisors = _supervisor_roles() if opencode else set()
    antigravity = _antigravity_spec("antigravity" in _targets(h))
    outputs = []
    for source in sorted(UPSTREAM_AGENTS.glob("*.md")):
        if source.stem in UNWRAPPED:
            continue
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, ValueError) as e:
            raise ComposeError([f"{source}: {e}"]) from e
        opening, _, rest = text.partition("---\n")
        front, separator, body = rest.partition("\n---\n")
        match = re.search(r"^tools: \[([^\n]*)\]$", front, re.MULTILINE)
        if opening or not separator or not _plain_block(front) or not match or len(re.findall(r"^tools\s*:", front, re.MULTILINE)) != 1:
            raise ComposeError([f"{source}: tools must be one inline allowlist in plain frontmatter"])
        tools = [item.strip() for item in match[1].split(",")]
        if any(not re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9_]*|mcp__[A-Za-z0-9._-]+__\*)", item) for item in tools):
            raise ComposeError([f"{source}: ambiguous tools allowlist"])
        tools = [item for item in tools if not item.startswith("mcp__")]
        granted = dict(h.mcp_grants).get(source.stem, ()) if h else ()
        tools.extend(f"mcp__{name}__*" for name in granted)
        front = front[:match.start()] + "tools: [" + ", ".join(tools) + "]" + front[match.end():]
        text = f"---\n{front}\n---\n{body}"
        if not own:
            text = CORE_REF.sub(r"`.agentic/upstream/\1`", text)
        body = text.partition("\n---\n")[2]
        outputs.append(Output(f"{AGENTS_DIR}/{source.name}", text))
        if h and "codex" in h.targets:
            outputs.append(_codex_wrapper(source, front, body))
        outputs.extend(_opencode_outputs(source, front, body, opencode, supervisors))
        outputs.extend(_antigravity_outputs(source, front, body, antigravity))
    return outputs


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
        if "antigravity" in h.targets:
            outputs.append(compose_antigravity(root, h))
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


OWNERSHIP = (
    (CODEX_AGENTS, CODEX_MARKER,
     ("move model settings to [agents].default_subagent_model in .codex/config.toml or select a model "
      "when spawning, migrate other needed settings, delete this file, and rerun")),
    (OPENCODE_AGENTS, OPENCODE_MARKER,
     "move the front matter and body it needs to an entry for that role in opencode.jsonc, delete the file, and rerun"),
    (ANTIGRAVITY_AGENTS, OPENCODE_MARKER,
     "move custom settings to a separate agent file, delete this file, and rerun"),
)


def _body_lines(text: str) -> list[str]:
    """The lines after a leading front matter block, or all lines when the file has none or it is unclosed."""
    lines = text.splitlines()
    if lines[:1] != ["---"]:
        return lines
    for index, line in enumerate(lines[1:], start=1):
        if line == "---":
            return lines[index + 1:]
    return lines


def _marked(folder: str, text: str, marker: str) -> bool:
    """Whether the marker is the file's first content line, after the front matter of a Markdown agent file."""
    lines = _body_lines(text) if folder in (OPENCODE_AGENTS, ANTIGRAVITY_AGENTS) else text.splitlines()
    return next((line for line in lines if line.strip()), "") == marker


def check_wrapper_ownership(root: Path, outputs: list[Output]) -> None:
    """Refuse a generated wrapper that is unmarked, a symlink, or not a regular file, before any write."""
    for output in outputs:
        spec = next((s for s in OWNERSHIP if output.path.startswith(s[0] + "/")), None)
        if spec is None:
            continue
        folder, marker, hint = spec
        path = root
        parts = Path(output.path).parts
        for index, part in enumerate(parts):
            path = path / part
            if path.is_symlink():
                raise ComposeError([f"{output.path}: symlink in output path; refusing to read or write"])
            if index < len(parts) - 1 and path.exists() and not path.is_dir():
                raise ComposeError([f"{output.path}: output parent is not a directory"])
        try:
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
            marked = _marked(folder, text, marker)
            if path.exists() and not marked:
                raise ComposeError([f"{output.path}: unmarked or non-regular file; {hint}"])
        except (OSError, ValueError) as e:
            raise ComposeError([f"{output.path}: cannot read: {e}"]) from e


def _check_folders(root: Path, real_root: Path, outputs: list[Output]) -> None:
    """Refuse any output whose folder holds a symlink in its path or resolves outside the repository."""
    for o in outputs:
        folder = (root / o.path).parent
        escape = ComposeError([f"{o.path}: output folder resolves outside the repository; refusing to write"])
        walk = real_root
        for part in Path(o.path).parent.parts:
            walk = walk / part
            if walk.is_symlink() or (walk.exists() and walk.resolve() != walk):
                raise escape
        try:
            folder.mkdir(parents=True, exist_ok=True)
            inside = folder.resolve() == real_root / Path(o.path).parent
        except OSError as e:
            raise ComposeError([f"{o.path}: cannot write: {e}"]) from e
        if not inside:
            raise escape


def _write_temp(root: Path, o: Output, pending: list[tuple[Path, Path, str]]) -> None:
    """Write one output to a fresh temp file beside it, keeping the mode of the file it replaces."""
    path = root / o.path
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        mode = 0o666 & ~UMASK
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".compose-tmp")
    pending.append((Path(name), path, o.path))
    try:
        os.fchmod(fd, mode)
        f = os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise
    with f:
        f.write(o.text)


def write_all(root: Path, outputs: list[Output]) -> None:
    """Write every output to a unique temp file beside it, then replace them one by one.

    Each temp file takes the mode of the output it replaces, or the umask default for a new file. An output
    folder with a symlink in its path, or that resolves outside the repository, is refused before anything
    is written. An OSError is a ComposeError naming the path that failed and the outputs already replaced.
    The replaces are not atomic as a set, so a failure after the first leaves a partial update; a rerun
    reconciles it. Unreplaced temp files are always removed.
    """
    real_root = root.resolve()
    _check_folders(root, real_root, outputs)
    pending: list[tuple[Path, Path, str]] = []
    replaced: list[str] = []
    current = outputs[0].path if outputs else ""
    try:
        for o in outputs:
            current = o.path
            _write_temp(root, o, pending)
        while pending:
            temp, path, current = pending[0]
            temp.replace(path)
            replaced.append(current)
            pending.pop(0)
    except (OSError, ValueError) as e:
        done = ", ".join(replaced) if replaced else "none"
        raise ComposeError([f"{current}: cannot write: {e}; outputs already replaced: {done}; rerun to reconcile"]) from e
    finally:
        for temp, _, _ in pending:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Compose, or with --check report drift; see the module docstring for exit codes."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--check", action="store_true", help="report drift and write nothing")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    today = date.today()
    try:
        harness = load_harness(root, today)
        wrappers = compose_wrappers(root, harness)
        if harness is None:
            if not wrappers:
                print(f"compose_harness: no [harness] table in {CONFIG}; nothing to do")
                return 0
            outputs = wrappers
        else:
            for warning in stale_tiers(harness, today):
                print(warning, file=sys.stderr)
            outputs = compose(root, harness) + wrappers
        check_wrapper_ownership(root, outputs)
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
