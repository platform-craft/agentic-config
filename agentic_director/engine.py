"""Decide one permission request: approve it once, stop for the director, deny it, or reject it with a rewrite hint.

`decide` never returns "always". Rules match each simple command's argv (see `shell.segments`),
so text inside here-documents and quoted arguments is not mistaken for a command. Two checks stay
on raw text because a clean argv can hide them: references to secret-looking paths or credential
variables (a here-document fed to an interpreter is dropped from argv), and a working directory
outside the unit's worktree.
"""

import os
import re
from os.path import abspath, expanduser, join, normpath, realpath

from .shell import Unparsable, segments, strip_heredocs

ONCE, STOP, DENY, REJECT = "once", "stop", "deny", "reject"

# Starts every git rule, so `git -C dir` and global options such as `--no-pager` still match.
# One alternative per token keeps the match linear in the number of options.
GIT = r"^git(\s+(-[Cc]\s+\S+|--(git-dir|work-tree|namespace)\s+\S+|-[\w-]+(=\S+)?))*\s+"
# Recursive force-removal, flags in any order; `_segment_rule` lets it pass for a safe build target.
RM_RF = r"^rm\b(?=.*\s(-[a-zA-Z]*[rR]|--recursive\b))(?=.*\s(-[a-zA-Z]*f|--force\b))"
# Matched against each simple command, joined with spaces. Always applied; layers only add.
BASE_FORBIDDEN = [
    # hook and signing bypass; abbreviated options only for git
    r"--no-verify|--no-gpg-sign|(?i:core\.hookspath)|^git\b.*\s(--no-veri\w*|--no-gpg\w*)",
    # force, default-branch, delete, and bulk pushes
    GIT + r"push\b.*(--force|\s-[a-zA-Z]*[fd]|\s\+|\bmain\b|\bmaster\b|--delete\b|\s:|--all\b"
          r"|--mirror\b|--prune\b)",
    r"^git tag\s+(-[afsd]\b|[^-\s])|^git push\b.*(--tags|refs/tags)",
    r"^(env|printenv)(\s|$)|^export -p\b|^set$",
    RM_RF,
    # bulk staging and discarding the working tree
    GIT + r"(add\b.*\s(-[a-zA-Z]*[Au][a-zA-Z]*|--all|--update|\./?)(\s|$)|(checkout|restore)\b.*\s\./?(\s|$)"
          r"|(checkout|switch)\b.*\s(-f|--force|--discard-changes)\b)",
    # history rewrites and destructive cleanup
    GIT + r"(commit\b.*\s(--am\w*|--all\b|-[a-zA-Z]*[an])|reset\b.*\s--ha\w*|clean\b.*\s(-\w*f|--force\b)"
          r"|branch\b.*\s-[a-zA-Z]*D|branch\b(?=.*\s(-[a-zA-Z]*d|--delete\b))(?=.*\s(-[a-zA-Z]*f|--force\b))"
          r"|stash\s+(drop|clear)\b)",
    # find actions that run or delete
    r"^find\b.*\s-(delete|exec|execdir|ok|okdir)\b",
    # host merges, repository deletes, and direct host API calls
    r"^(gh|tea)\s+((pr|pulls?)\s+merge|repos?\s+delete)\b|^(gh|tea)\s+api\b.*/merges?\b"
    r"|^gh\s+api\b(?=.*\s(-X\s*|--method[\s=])(?i:delete|patch|put)\b).*\brepos/"
    r"|^(curl|wget)\b.*(/api/v\d+/repos/|api\.github\.com/)",
]
# Persistent git config can make the runner's own git run a command (filters, fsmonitor, sshCommand,
# ext:: remotes), so these bounce back with a hint instead of reaching a human.
CONFIG_WRITE = ("add", "unset", "unset-all", "replace-all", "rename-section", "remove-section", "edit")
CONFIG_READ = ("get", "get-all", "get-regexp", "get-urlmatch", "list", "get-color", "get-colorbool")
CONFIG_VALUE = ("file", "blob", "default", "type")  # long options that take the next word as a value
CONFIG_SUB = {"set", "unset", "rename-section", "remove-section", "edit"}
CONFIG_HINT = "persistent git config is not allowed; use `git -c key=value <cmd>` for one command"
REMOTE_HINT = "adding or changing remotes is not allowed"
GIT_DIR_HINT = "files under .git are not editable"
ALIAS_HINT = "one-shot git aliases are not allowed"
WRAPPER_HINT = "run the program directly, without wrappers"
FUNC_HINT = "define functions in a script file"
DEPTH_HINT = "nested shell strings are too deep; run the commands directly"
MAX_DEPTH = 3
# Wrappers that run the next word: the options of each that take a separate value, and how many
# operands precede the command (a duration, a lock file, a CPU mask).
WRAPPERS = {"command": ((), 0), "builtin": ((), 0), "exec": (("-a",), 0), "nohup": ((), 0),
            "time": (("-f", "-o", "--format", "--output"), 0), "setsid": ((), 0), "unbuffer": ((), 0),
            "env": (("-u", "-C", "--unset", "--chdir"), 0), "nice": (("-n", "--adjustment"), 0),
            "timeout": (("-s", "-k", "--signal", "--kill-after"), 1), "stdbuf": (("-i", "-o", "-e"), 0),
            "ionice": (("-c", "-n", "-p", "-P", "-u"), 0), "chrt": ((), 1),
            "flock": (("-w", "-E"), 1), "taskset": ((), 1),
            "strace": (("-e", "-o", "-p", "-s", "-u", "-E", "-a", "-O", "-S", "-P", "-b", "-I", "-X"), 0),
            "xargs": (("-I", "-n", "-P", "-s", "-L", "-d", "-E", "-a", "--max-args", "--max-procs", "--max-lines",
                       "--max-chars", "--delimiter", "--arg-file", "--replace", "--eof"), 0)}
SHELL_WORDS = {"!", "if", "then", "elif", "else", "do", "while", "until"}
GIT_GLOBAL_VALUE = {"-C", "-c", "--config-env", "--git-dir", "--work-tree", "--namespace", "--attr-source",
                    "--super-prefix"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "fish"}
WRITERS = {"truncate", "tee"}
# A path naming a git directory, the `.bare` common dir, or the home git config. Obfuscation (globs,
# variables) is accepted residual risk; the runner's own hardening covers it.
GITISH = r"\.git(?![\w.-])|(?<![\w.-])(\.bare|\.gitconfig|\.config/git|config\.worktree|info/attributes)(?![\w.-])"
REDIRECT = r"^(\d*|&)(>>?|>\|)(?!&)(.*)$"
# MCP tool names with a risky verb; matched against the lowercased tool name of a call.
TOOL_FORBIDDEN = r"^mcp__.*(merge|delete|admin|remove|trash|destroy|purge|transfer|force_push|unlink|drop_)"
# Risky verbs that read tools (`TOOL_READ`) may name, such as `list_tags` or `get_release`.
TOOL_WRITE_FORBIDDEN = r"^mcp__.*([_-](tag|release|archive)|protection)"
# MCP arguments (sorted JSON, any case) that merge or delete, in any MCP call. The lookahead and
# possessive quantifiers keep each key or value one linear scan.
TOOL_ARGS_FORBIDDEN = (r'"[\w-]*(method|action|do|style|op|operation)":\s*(\[\s*)?'
                       r'"(?=[\w-]*?(merge|delete|squash|rebase|fast-forward))[\w-]*+"'
                       r'|"merged":\s*true|"state":\s*"merged"')
# MCP arguments that write to the default branch; reads may name it. `base` and source-side keys
# (`old_`, `from_`, `source_`, `base_`, `prefix`) are left out, because opening a pull request
# against the default branch or branching from it is routine.
TOOL_ARGS_MAIN = r'"(?!(old|from|source|base)_|prefix")(?=[\w-]*?(branch|ref|head|target))[\w-]*+":\s*(\[\s*)?"(refs/)?(heads/)?(main|master)"'
TOOL_READ = r"__(get|list|search|read|view)_\w*$"
# Longest MCP argument text the engine reads; a longer call stops unread.
MAX_TOOL_ARGS = 65536
# A merge is routine only when it pulls the default branch into the current one.
MERGE_ALLOWED = r"^git merge (--no-edit |--ff-only )*origin/(main|master)$"
# A recursive force-remove is routine only when every target is under a build directory.
SAFE_RM_TARGET = r"^(\./)?([\w.-]+/)*build/\S+"

# Raw text: secret-looking paths and credential variables, wherever they appear.
SECRET_TEXT = [
    # secret file and directory names
    r"(^|[\s/\"'=<:(])([\w.-]*\.env(rc)?(\.\w+)?|\.netrc|\.pgpass|\.git-credentials"
    r"|\.?credentials(\.\w+)?|auth\.json|\.mcp\.json|\.(ssh|gnupg|aws|direnv))(?![\w-])",
    # harness, host CLI, and system config directories
    r"(~|\$\{?HOME\}?|/home/[^/\s]+|/root)/\.(codex|config/(opencode|gh|tea)|local/share/opencode)\b"
    r"|(^|/)(ssh|gnupg)/",
    # key material and tools
    r"\.(pem|key|p12|hprof)\b|\bid_(rsa|ed25519|ecdsa)\b|settings\.local\.json|\bdirenv\b",
    # credential variable names, bare or expanded
    r"\b[A-Z0-9_]*(_TOKEN|_API_KEY|_SECRET[A-Z0-9_]*|PASSWORD)\b|\$\{?(TOKEN|API_KEY|SECRET)\b",
]


NEWLINES = str.maketrans("\n\r", "  ")


def _first(patterns: list[str], text: str, flags: int = 0) -> str | None:
    return next((p for p in patterns if re.search(p, text, flags)), None)


def _outside(path: str, root: str | None, allowed: list[str]) -> bool:
    if not root or not path.startswith(("/", "~")):
        return False
    path = normpath(abspath(expanduser(path)))
    return not any(path == d or path.startswith(d.rstrip("/") + "/") for d in [root, *allowed])


def _resolved(path: str, base: str | None) -> str | None:
    """The real location of a file-tool path (symlinks followed), or None when it cannot be a name."""
    try:
        path = expanduser(path)
        return realpath(join(base, path) if base else path)
    except ValueError:
        return None


def _rough_rule(command: str, forbidden: list[str]) -> str | None:
    """Check each piece of text the scanner could not read, split on shell punctuation by whitespace."""
    for piece in re.split(r"[;&|\n(){}`]|\$\(", command):
        if (argv := piece.split()) and (why := _segment_rule(argv, forbidden)):
            return why
    return None


def _program(argv: list[str]) -> tuple[list[str], list[str], bool] | None:
    """The command `argv` runs: grammar words, wrappers, `NAME=value` words and a program path stripped.

    Returns `(words, git_globals, via_xargs)`. For git `words` starts `["git", subcommand]` and the global
    options are split off. Returns `None` when the program word cannot be told.
    """
    words, xargs, group = list(argv), False, False
    for _ in range(8):
        while words:
            if re.match(r"[A-Za-z_]\w*=", words[0]) or words[0] in SHELL_WORDS:
                words.pop(0)
            elif words[0][:1] in ("(", "{"):
                group, words[0] = True, words[0].lstrip("({")
                words = words if words[0] else words[1:]
            else:
                break
        if not words:
            return [], [], xargs
        name = words[0].rsplit("/", 1)[-1]
        if name == "nix" and words[1:2] in (["develop"], ["shell"]):
            at = next((i for i, t in enumerate(words) if t in ("-c", "--command")), None)
            if at is None:
                break
            words = words[at + 1:]
            continue
        if name not in WRAPPERS or name == "command" and any(re.fullmatch(r"-[a-zA-Z]*[vV]", t) for t in words[1:2]):
            break  # `command -v x` looks a program up, it runs nothing
        values, operands = WRAPPERS[name]
        xargs = xargs or name == "xargs"
        i = 1
        while i < len(words) and words[i].startswith("-") and words[i] != "-":
            if words[i] == "--":
                i += 1
                break
            if name == "env" and words[i].startswith(("-S", "--split")):
                return None
            i += 2 if words[i] in values else 1
        words = words[i + operands:]
    else:
        return None
    words[0] = words[0].rsplit("/", 1)[-1]
    if group and words[-1].endswith(")") and "(" not in words[-1]:
        words[-1] = words[-1].rstrip(")")
    flags: list[str] = []
    if words[0] == "git":
        i = 1
        while i < len(words) and words[i].startswith("-"):
            n = 2 if words[i] in GIT_GLOBAL_VALUE else 1
            flags += words[i:i + n]
            i += n
        words = ["git", *words[i:]]
    return words, flags, xargs


def _git_forms(argv: list[str]) -> list[list[str]]:
    """`argv` as written, with wrappers stripped, and from each later word that is `git`, so no wrapper hides a git command."""
    forms = [argv]
    if (prog := _program(argv)) and prog[0] and prog[0] != argv:
        forms.append(prog[0])
    for i, t in enumerate(argv[1:], 1):
        if t.rsplit("/", 1)[-1] == "git" and (sub := _program(argv[i:])) and sub[0]:
            forms.append(sub[0])
    return forms


def _segment_rule(argv: list[str], forbidden: list[str]) -> str | None:
    """The forbidden pattern a command matches, read as written and again with wrappers and options stripped."""
    for form in _git_forms(argv):
        text = " ".join(form).translate(NEWLINES)  # a newline in an argument must not end a `.*` match
        if form[0] in ("sudo", "doas"):
            return "privilege escalation"
        if form[:2] == ["git", "merge"]:
            why = None if re.search(MERGE_ALLOWED, text) else "git merge (not origin/main)"
        else:
            why = _first(forbidden, text)
            if why == RM_RF:
                targets = [a for a in form[1:] if not a.startswith("-")]
                if targets and all(re.search(SAFE_RM_TARGET, t) and ".." not in t.split("/") for t in targets):
                    why = _first([p for p in forbidden if p != RM_RF], text)
        if why:
            return why
    return None


def _config_rule(args: list[str]) -> str | None:
    """The hint for `git config` arguments (after `config`) that write, else `None`."""
    pos: list[str] = []
    read = False
    skip = False
    for t in args:
        if skip:
            skip = False
        elif t.startswith("--") and len(t) > 2:
            name = t[2:].split("=")[0]
            if any(w.startswith(name) for w in CONFIG_WRITE) and name not in CONFIG_READ:
                return CONFIG_HINT
            read = read or any(r.startswith(name) for r in CONFIG_READ)
            skip = "=" not in t and len(name) > 2 and any(v.startswith(name) for v in CONFIG_VALUE)
        elif t.startswith("-") and len(t) > 1:
            if "e" in t:
                return CONFIG_HINT
            read = read or "l" in t
            skip = t[-1] in "ft"
        else:
            pos.append(t)
    if pos[:1] and pos[0] in CONFIG_SUB:
        return CONFIG_HINT
    if read or pos[:1] in (["get"], ["list"]):
        return None
    return CONFIG_HINT if len(pos) > 1 else None


def _writes_git_dir(argv: list[str], cmd: list[str]) -> bool:
    """Whether a command redirects into, writes to, or enters a git directory or the home git config."""
    for i, t in enumerate(argv):
        if (m := re.match(REDIRECT, t)) and (m[3] or argv[i + 1:i + 2]) \
                and re.search(GITISH, m[3] or argv[i + 1]):
            return True
    if not cmd:
        return False
    name, rest = cmd[0], cmd[1:]
    if name in ("cd", "pushd"):
        return any(re.search(GITISH, t) for t in rest)
    if name == "dd":
        return any(t.startswith("of=") and re.search(GITISH, t) for t in rest)
    if name in ("cp", "mv", "install", "ln"):  # only the destination is written, but a link may point anywhere
        targets = [t for t in rest if not t.startswith("-")][None if name == "ln" else -1:]
        targets += [rest[i + 1] for i, t in enumerate(rest[:-1]) if t == "-t"]
        targets += [t.split("=", 1)[1] for t in rest if t.startswith("--target-directory=")]
        return any(re.search(GITISH, t) for t in targets)
    inplace = name in ("sed", "perl") and any(re.match(r"-[^-e]*i|--in-place", t) for t in rest)
    code = re.fullmatch(r"python[\d.]*|perl|node|ruby", name) and any(re.match(r"-[a-zA-Z]*[ceE]", t) for t in rest)
    return bool(name in WRITERS or inplace or code) and any(re.search(GITISH, t) for t in rest)


def _nested(cmd: list[str]) -> str | None:
    """The shell string a `sh -c`, `eval`, `watch`, `su -c`, or `script -c` command runs, or `None`."""
    name = cmd[0]
    if name == "eval":
        return " ".join(cmd[1:])
    if name == "busybox" and cmd[1:2] and cmd[1] in SHELLS:
        return _nested(cmd[1:])
    if name == "watch":
        i = 1
        while i < len(cmd) and cmd[i].startswith("-"):
            i += 2 if cmd[i] in ("-n", "--interval") else 1
        return " ".join(cmd[i:]) or None
    if name in SHELLS or name in ("su", "script"):
        i = 1
        while i < len(cmd) and cmd[i].startswith(("-", "+")):
            if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*|--command", cmd[i]):
                i += 2 if cmd[i + 1:i + 2] == ["--"] else 1
                return cmd[i] if i < len(cmd) else None
            i += 2 if cmd[i] in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file") else 1
    return None


def _substitutions(text: str) -> list[str]:
    """The text inside each top-level `$(...)` and backtick pair, skipping single-quoted text."""
    out, i, n, quote = [], 0, len(text), ""
    while i < n:
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = "" if quote == c else (quote or c)
        elif text.startswith(("$(", "<(", ">("), i) and not text.startswith("$((", i):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += (text[j] == "(") - (text[j] == ")")
                j += 1
            out.append(text[i + 2:j - 1])
            i = j - 1
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            out.append(text[i + 1:j])
            i = j
        i += 1
    return [re.sub(r"<<-?\s*(['\"]?)\w+\1", "", t).strip() for t in out]  # a here-document body is data


def _git_rule(cmd: list[str], opts: list[str], xargs: bool) -> str | None:
    """The hint for a git alias, config write, or remote change; xargs supplies unseen arguments, so it counts as a write."""
    if any(re.match(r"(--config-env=)?alias\.", o, re.I) for o in opts):
        return ALIAS_HINT
    if cmd[:2] == ["git", "config"]:
        return CONFIG_HINT if xargs else _config_rule(cmd[2:])
    if cmd[:2] == ["git", "remote"]:
        pos = [t for t in cmd[2:] if not t.startswith("-")]
        return REMOTE_HINT if xargs or pos[:1] and pos[0] in ("add", "set-url", "rename") else None
    return None


def _reject_rule(argv: list[str]) -> str | None:
    """The rewrite hint for a function definition, a persistent git config write, a remote change, an alias, or a
    write into a git directory; `None` when the command is fine."""
    if re.match(r"[\w.-]+\(\)|function$", argv[0]) or argv[1:2] == ["()"]:
        return FUNC_HINT
    prog = _program(argv)
    if prog is None:
        return WRAPPER_HINT
    if _writes_git_dir(argv, prog[0]):
        return GIT_DIR_HINT
    if hint := _git_rule(*prog):
        return hint
    for i, t in enumerate(argv[1:], 1):  # an unlisted wrapper cannot hide a git command
        if t.rsplit("/", 1)[-1] == "git" and (sub := _program(argv[i:])) and (hint := _git_rule(*sub)):
            return hint
    return None


def _git_dir_path(real: str, root: str) -> bool:
    """Whether a resolved file-tool path is in a git directory: `.git`, `.bare`, a bare `*.git`, or its config."""
    base = root if real.startswith(root + "/") else ""
    here = base
    for part in real[len(base):].split("/")[1:]:
        here = f"{here}/{part}"
        if part in (".git", ".bare") or part.endswith(".git") and _is_git_dir(here):
            return True
    parent, name = os.path.split(real)
    return name in {"config", "config.worktree"} and _is_git_dir(parent)


def _is_git_dir(path: str) -> bool:
    return os.path.isfile(join(path, "HEAD")) and os.path.isdir(join(path, "objects"))


def _tool_rule(tool: str, args: str, mode: str, forbidden: list[str], deny: list[str],
               allow: list[list[str]]) -> tuple[str, str, str] | None:
    """Verdict for an MCP call by its full tool name and arguments; `None` lets it pass."""
    if why := _first(deny, tool, re.I):
        return DENY, "denied", why
    write = not re.search(TOOL_READ, tool)
    if _first([TOOL_FORBIDDEN, *forbidden], tool, re.I) or re.search(TOOL_ARGS_FORBIDDEN, args, re.I) \
            or write and (re.search(TOOL_WRITE_FORBIDDEN, tool) or re.search(TOOL_ARGS_MAIN, args, re.I)):
        return STOP, "forbidden", f"tool {tool}"
    if mode == "allowlist" and [tool] not in allow:
        return STOP, "unlisted", f"tool {tool}"
    return None


def decide(request: dict, policy=None) -> tuple[str, str, str]:
    """Return `(verdict, kind, detail)` for one normalized request.

    `request` holds `harness`, `label`, `cwd`, optional `root` (the worktree), `tool`, and either
    `command` (shell), `path` (file tools), or `args` (an MCP call's arguments as JSON). `policy`
    is any object with optional attributes `mode` ("denylist" or "allowlist"), `forbidden`,
    `deny`, `allow` (argv prefixes),
    `allowed_dirs`, and `grant_for(cwd, argv)`; `None` means the built-in denylist alone.
    `detail` names the pattern that decided. A pass that needed a grant returns kind `grant`
    with the grant ids in `detail`, for the audit log.
    """
    mode = getattr(policy, "mode", "denylist")
    forbidden = BASE_FORBIDDEN + list(getattr(policy, "forbidden", []))
    deny = list(getattr(policy, "deny", []))
    allow = [list(p) for p in getattr(policy, "allow", [])]
    allowed_dirs = list(getattr(policy, "allowed_dirs", []))
    grant_for = getattr(policy, "grant_for", lambda cwd, argv: None)
    root, cwd = request.get("root"), request.get("cwd")

    if len(request.get("args") or "") > MAX_TOOL_ARGS:
        return STOP, "forbidden", f"tool arguments over {MAX_TOOL_ARGS} characters"
    raw = request.get("command") or request.get("path") or request.get("args") or ""
    if why := _first(SECRET_TEXT, raw):
        return STOP, "forbidden", f"secret-text {why}"
    if cwd and _outside(cwd, root, allowed_dirs):
        return STOP, "outside", f"cwd {cwd}"
    if "path" in request and request.get("tool") in {"edit", "write"}:
        real = _resolved(request["path"], cwd or root) if root else None
        if not root or real is None or _outside(real, realpath(root), [realpath(d) for d in allowed_dirs]):
            return STOP, "outside", f"write {request['path']}"
        if _git_dir_path(real, realpath(root)):
            return REJECT, "rejected", GIT_DIR_HINT
    tool = request.get("tool") or ""
    if "command" not in request and tool.startswith("mcp__"):
        layers = list(getattr(policy, "forbidden", []))
        if verdict := _tool_rule(tool, request.get("args") or "", mode, layers, deny, allow):
            return verdict
    if "command" not in request:
        return ONCE, "", "file tool"

    depth = request.get("_depth", 0)
    if depth > MAX_DEPTH:
        return REJECT, "rejected", DEPTH_HINT
    granted: list[str] = []
    rejected: tuple[str, str] | None = None

    def nested(inner: str) -> tuple[str, str, str] | None:
        """Decide a shell string as a command of its own; a stop or deny ends the request, a reject is kept."""
        nonlocal rejected
        verdict, kind, detail = decide({**request, "command": inner, "_depth": depth + 1}, policy)
        if verdict == REJECT:
            rejected = rejected or (kind, detail)
        elif kind == "grant":
            granted.extend(detail.split(","))
        return (verdict, kind, detail) if verdict in (STOP, DENY) else None

    try:
        bodies: list[str] = []
        parts = segments(request["command"], bodies)
    except Unparsable as e:
        if why := _rough_rule(request["command"], forbidden):  # a forbidden command must not hide in bad syntax
            return STOP, "forbidden", f"in unreadable command: {why}"
        return REJECT, "unparsable", str(e)  # the detail says how to rewrite it
    for text in ["\n".join(bodies).replace("\\\n", ""), *bodies] if bodies else []:  # backstop: joined as a shell reads it, and line by line
        try:
            for argv in segments(text):
                if why := _segment_rule(argv, forbidden):
                    return STOP, "forbidden", f"here-document body: {why}"
        except Unparsable:
            if why := _rough_rule(text, forbidden):
                return STOP, "forbidden", f"here-document body: {why}"
    for inner in _substitutions(strip_heredocs(request["command"])):
        if inner and (verdict := nested(inner)):
            return verdict
    for n, argv in enumerate(parts):
        text = " ".join(argv).translate(NEWLINES)
        if argv[0] in {"cd", "pushd"} and len(argv) > 1 and _outside(argv[1], root, allowed_dirs):
            return STOP, "outside", f"cd {argv[1]}"
        if why := _first(deny, text):
            return DENY, "denied", why
        why = _segment_rule(argv, forbidden)
        unlisted = mode == "allowlist" and not any(argv[: len(p)] == p for p in allow)
        if why or unlisted:
            if grant := grant_for(cwd, argv):
                granted.append(str(grant.get("id") if isinstance(grant, dict) else
                                   getattr(grant, "id", grant)))
                continue
            return STOP, "forbidden" if why else "unlisted", why or text
        prog = _program(argv)
        inner = _nested(prog[0]) if prog and prog[0] else None
        if inner is not None and (verdict := nested(inner)):
            return verdict
        if n and parts[n - 1][-1] in (">", ">>") and re.search(GITISH, argv[0]):  # `>|` splits into two segments
            rejected = rejected or ("rejected", GIT_DIR_HINT)
        if not rejected and (hint := _reject_rule(argv)):  # a later forbidden segment still stops
            rejected = ("rejected", hint)
    if rejected:
        return REJECT, *rejected
    if granted:
        return ONCE, "grant", ",".join(granted)
    return ONCE, "", f"{len(parts)} segment(s)"
