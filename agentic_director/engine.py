"""Decide one permission request: approve it once, stop for the director, deny it, or reject it with a rewrite hint.

`decide` never returns "always". Rules match each simple command's argv (see `shell.segments`),
so text inside here-documents and quoted arguments is not mistaken for a command. Two checks stay
on raw text because a clean argv can hide them: references to secret-looking paths or credential
variables (a here-document fed to an interpreter is dropped from argv), and a working directory
outside the unit's worktree.
"""

import os
import re
from glob import iglob
from itertools import islice
from os.path import abspath, dirname, expanduser, join, normpath, realpath
from typing import Any

from .shell import Unparsable, redirect_targets, segments, strip_heredocs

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
    (r"^(gh|tea)\s+((pr|pulls?)\s+merge|repos?\s+delete)\b|^(gh|tea)\s+api\b.*/merges?\b"
     r"|^gh\s+api\b(?=.*\s(-X\s*|--method[\s=])(?i:delete|patch|put)\b).*\brepos/"
     r"|^(curl|wget)\b.*(/api/v\d+/repos/|api\.github\.com/)"),
]
# Persistent git config can make the runner's own git run a command (filters, fsmonitor, sshCommand,
# ext:: remotes), so these bounce back with a hint instead of reaching a human.
CONFIG_WRITE = ("add", "unset", "unset-all", "replace-all", "rename-section", "remove-section", "edit")
CONFIG_READ = ("get", "get-all", "get-regexp", "get-urlmatch", "list", "get-color", "get-colorbool")
CONFIG_VALUE = ("file", "blob", "default", "type")  # long options that take the next word as a value
LONG_OPTION_MIN = 3  # a `--…` token names an option only when it is longer than the bare `--`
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
MAKERS = {"touch", "mkdir", "rm", "rmdir"}  # write targets for the outside check only, not the git-dir rule
OUTSIDE_WRITE_HINT = ("writes outside the worktree are not allowed; "
                      "write to a path inside the worktree or an allowed_dirs entry")
UNRESOLVED_WRITE_HINT = "a write target with $, backticks, braces or ~user cannot be checked; name a literal path"
DEV_TARGET = r"/dev/(null|stdout|stderr|tty|fd/\d+)"
UNRESOLVED = r"[$`]|\{[^}]*(,|\.\.)[^}]*\}|^~[^/]|^="  # `=cmd` expands to a path in zsh
VALUE_LONG = ("target-directory", "suffix", "mode", "owner", "group", "strip-program")
GLOB = r"[*?\[]"
INPLACE = r"-[^-e]*i|--in-place"
MAX_BASES, MAX_GLOB = 8, 1000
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
    (r"(^|[\s/\"'=<:(])([\w.-]*\.env(rc)?(\.\w+)?|\.netrc|\.pgpass|\.git-credentials"
     r"|\.?credentials(\.\w+)?|auth\.json|\.mcp\.json|\.(ssh|gnupg|aws|direnv))(?![\w-])"),
    # harness, host CLI, and system config directories
    (r"(~|\$\{?HOME\}?|/home/[^/\s]+|/root)/\.(codex|config/(opencode|gh|tea)|local/share/opencode)\b"
     r"|(^|/)(ssh|gnupg)/"),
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


def _skip_words(words: list[str]) -> tuple[bool, list[str]]:
    """Drop the leading `NAME=value` words, grammar words and a `(` or `{` group opener; say whether a group opened."""
    group = False
    while words:
        if re.match(r"[A-Za-z_]\w*=", words[0]) or words[0] in SHELL_WORDS:
            words.pop(0)
        elif words[0][:1] in ("(", "{"):
            group, words[0] = True, words[0].lstrip("({")
            words = words if words[0] else words[1:]
        else:
            break
    return group, words


def _nix_command(words: list[str]) -> list[str] | None:
    """The command `nix develop` or `nix shell` runs, or `None` when it names none."""
    at = next((i for i, t in enumerate(words) if t in ("-c", "--command")), None)
    return None if at is None else words[at + 1:]


def _runs(name: str, words: list[str]) -> bool:
    """Whether `name` is a wrapper that runs the words after it; `command -v x` looks a program up, it runs nothing."""
    return name in WRAPPERS and not (name == "command" and any(re.fullmatch(r"-[a-zA-Z]*[vV]", t) for t in words[1:2]))


def _wrapper_words(words: list[str], name: str) -> list[str] | None:
    """The words a wrapper runs, its options and operands dropped; `None` for `env -S`, which packs them."""
    values, operands = WRAPPERS[name]
    i = 1
    while i < len(words) and words[i].startswith("-") and words[i] != "-":
        if words[i] == "--":
            i += 1
            break
        if name == "env" and words[i].startswith(("-S", "--split")):
            return None
        i += 2 if words[i] in values else 1
    return words[i + operands:]


def _git_globals(words: list[str]) -> tuple[list[str], list[str]]:
    """The global options of a git command, and the words that are left: `git` and its subcommand."""
    flags: list[str] = []
    i = 1
    while i < len(words) and words[i].startswith("-"):
        n = 2 if words[i] in GIT_GLOBAL_VALUE else 1
        flags += words[i:i + n]
        i += n
    return flags, ["git", *words[i:]]


def _split_git(words: list[str], group: bool) -> tuple[list[str], list[str]]:
    """The command with a group's closing `)` and any git global options dropped: `(words, flags)`."""
    if group and words[-1].endswith(")") and "(" not in words[-1]:
        words[-1] = words[-1].rstrip(")")
    flags: list[str] = []
    if words[0] == "git":
        flags, words = _git_globals(words)
    return words, flags


def _program(argv: list[str]) -> tuple[list[str], list[str], bool] | None:
    """The command `argv` runs: grammar words, wrappers, `NAME=value` words and a program path stripped.

    Returns `(words, git_globals, via_xargs)`. For git `words` starts `["git", subcommand]` and the global
    options are split off. Returns `None` when the program word cannot be told.
    """
    words, xargs, group = list(argv), False, False
    for _ in range(8):
        opened, words = _skip_words(words)
        group = group or opened
        if not words:
            return [], [], xargs
        name = words[0].rsplit("/", 1)[-1]
        if name == "nix" and words[1:2] in (["develop"], ["shell"]):
            if (inner := _nix_command(words)) is None:
                break
            words = inner
            continue
        if not _runs(name, words):
            break
        xargs = xargs or name == "xargs"
        if (rest := _wrapper_words(words, name)) is None:
            return None
        words = rest
    else:
        return None
    words[0] = words[0].rsplit("/", 1)[-1]
    words, flags = _split_git(words, group)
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
        elif t.startswith("--") and len(t) >= LONG_OPTION_MIN:
            name = t[2:].split("=")[0]
            if any(w.startswith(name) for w in CONFIG_WRITE) and name not in CONFIG_READ:
                return CONFIG_HINT
            read = read or any(r.startswith(name) for r in CONFIG_READ)
            skip = "=" not in t and len(name) >= LONG_OPTION_MIN and any(v.startswith(name) for v in CONFIG_VALUE)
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


def _args(cmd: list[str]) -> list[str]:
    """The arguments of a command, without redirect operators and their targets."""
    out, skip = [], False
    for t in cmd[1:]:
        if skip:
            skip = False
        elif m := re.match(REDIRECT, t):
            skip = not m[3]
        else:
            out.append(t)
    return out


def _inplace(cmd: list[str]) -> bool:
    return cmd[0] in ("sed", "perl") and any(re.match(INPLACE, t) for t in cmd[1:])


def _operands(rest: list[str]) -> tuple[list[str], list[str], bool]:
    """The operands, the target directories (`-t DIR`, `--target-directory`) and whether the options were readable,
    for cp, mv, install or ln. The values of `-S`, `-m`, `-o`, `-g` and the long value options are dropped.
    A short cluster holding `t`, or an abbreviated long value option, cannot be read with certainty."""
    ops, tv, skip, ok = [], [], False, True
    for i, t in enumerate(rest):
        name, eq, val = t[2:].partition("=")
        if skip:
            skip = False
        elif t == "--":
            ops += rest[i + 1:]
            break
        elif t.startswith("--"):
            if name == "target-directory":
                tv += [val] if eq else rest[i + 1:i + 2]
            skip = name in VALUE_LONG and not eq
            ok = ok and (name in VALUE_LONG or not any(v.startswith(name) for v in VALUE_LONG))
        elif t == "-t":
            tv, skip = tv + rest[i + 1:i + 2], True
        elif t.startswith("-") and len(t) > 1 and "t" in t:
            ok = False
        elif re.fullmatch(r"-[a-zA-Z]*[Smog]", t):
            skip = True
        elif not t.startswith("-"):
            ops.append(t)
    return ops, tv, ok


MIN_LINK_OPERANDS = 2  # `ln` counts every operand as a write target until it has source and destination


def _link_sources(srcs: list[str], dest: list[str], tv: list[str]) -> list[str]:
    """The sources of a symbolic link, each relative one joined to every directory a link lands in."""
    homes = tv or [p for d in dest for p in (dirname(d) or ".", d)] or ["."]
    return [s for s in srcs if s.startswith(("/", "~"))] + [join(h, s) for s in srcs for h in homes
                                                            if not s.startswith(("/", "~"))]


def _link_targets(rest: list[str], ops: list[str], tv: list[str]) -> list[str]:
    """The paths `ln` writes: a link may point anywhere, and a hard link cannot be seen later, so every operand counts."""
    srcs = ops if tv or len(ops) < MIN_LINK_OPERANDS else ops[:-1]
    dest = (tv or ops[-1:]) if len(ops) > 1 else tv
    if any(re.fullmatch(r"-[a-zA-Z]*s[a-zA-Z]*|--symbolic", t) for t in rest):  # relative to the link's directory
        srcs = _link_sources(srcs, dest, tv)
    return dest + srcs


def _inplace_targets(name: str, rest: list[str]) -> list[str]:
    """The files `sed -i` or `perl -i` rewrites: every operand but the script, unless a code option carried the script."""
    code, skip, ops = False, False, []
    for t in rest:
        if skip:
            skip = False
        elif t.startswith("-") and len(t) > 1:
            skip = t in ("--expression", "--file") or bool(re.fullmatch(r"-[a-zA-Z0-9]*[efE]" if name == "perl" else r"-[a-zA-Z]*[ef]", t))
            code = code or skip or t.startswith(("--expression=", "--file="))
        else:
            ops.append(t)
    return ops if code else ops[1:]


def _write_targets(cmd: list[str]) -> list[str]:
    """The paths one simple command writes or links, other than redirect targets: each writer's file operands."""
    if not cmd:
        return []
    name, rest = cmd[0], _args(cmd)
    out, ok = [], True
    ops: list[str] = [t for t in rest if not t.startswith("-")]
    tv: list[str] = []
    if name in ("cp", "mv", "install", "ln"):
        ops, tv, ok = _operands(rest)
        out = [] if ok else ["$"]  # an unreadable option leaves the destination unknown
    if name == "dd":
        out += [t[3:] for t in rest if t.startswith("of=")]
    elif name in ("cp", "mv", "install"):  # only the destination is written
        out += tv or ops[-1:]
    elif name == "ln":
        out += _link_targets(rest, ops, tv)
    elif name in WRITERS:
        out += ops
    elif _inplace(cmd):
        out += _inplace_targets(name, rest)
    return out


def _writes_git_dir(cmd: list[str]) -> bool:
    """Whether a command writes to, or enters a git directory or the home git config."""
    targets = _write_targets(cmd)
    if cmd:
        code = re.fullmatch(r"python[\d.]*|perl|node|ruby", cmd[0]) and any(re.match(r"-[a-zA-Z]*[ceE]", t) for t in cmd[1:])
        if cmd[0] in ("cd", "pushd") or cmd[0] in WRITERS or _inplace(cmd) or code:
            targets += cmd[1:]
    return any(re.search(GITISH, t) for t in targets)


def _cd(cmd: list[str], bases: tuple[str, ...]) -> tuple[str, ...] | None:
    """The directories the shell may be in after a `cd`, `pushd` or `popd`: the old ones plus the new, or `None` when unknown."""
    name, rest = cmd[0], _args(cmd)
    ops = [t for t in rest if not re.fullmatch(r"-[a-zA-Z@]+|--", t)]
    op = ops[0] if ops else None
    if name == "popd" or len(ops) > 1 or (name == "pushd" and (op is None or any(re.fullmatch(r"-\w*n\w*", t) for t in rest))) \
            or (op and (re.fullmatch(r"[-+]\d*", op) or re.search(f"{UNRESOLVED}|{GLOB}", op))):
        return None
    to = realpath if any(re.fullmatch(r"-[a-zA-Z]*P[a-zA-Z]*", t) for t in rest) else normpath
    try:
        merged = tuple(dict.fromkeys((*bases, *(to(join(b, expanduser(op or "~"))) for b in bases))))
    except ValueError:
        return None
    return merged if len(merged) <= MAX_BASES else None


def _bases(parts: list[list[str]], start: tuple[str, ...] | None) -> list[tuple[str, ...] | None]:
    """The directories the shell may be in before each command, then after the last. A `cd` that may not run
    (`false && cd x`, a subshell, a pipeline) still adds its result, so a relative target must pass in all."""
    sets = [start]
    for argv in parts:
        cmd = (_program(argv) or ([],))[0]
        now = sets[-1]
        if now and cmd and cmd[0] in ("cd", "pushd", "popd"):
            now = _cd(cmd, now)
        elif now and cmd and re.search(r"\b(cd|pushd|popd)\b" + "|[$`]" * (cmd[0] == "eval"), _nested(cmd) or ""):  # `eval` runs in this shell
            now = None
        sets.append(now)
    return sets


def _write_rule(targets: list[str], bases: tuple[str, ...] | None, fence: tuple[str, list[str]]) -> str | None:
    """The hint for the first write target that resolves outside `fence` (worktree, allowed dirs) or cannot be
    resolved, else `None`. Relative targets must pass from every base; a glob must pass for every current match."""
    for t in (t.rstrip(")`") for t in targets):  # the text of an unquoted `$(...)` ends its last word
        if not t or re.fullmatch(DEV_TARGET, t):
            continue
        if t.startswith(("/proc/", "/dev/")):  # `/proc/self/cwd` and `/dev/fd/../cwd` reach the working directory
            return UNRESOLVED_WRITE_HINT
        relative = not t.startswith(("/", "~"))
        if re.search(UNRESOLVED, t) or (relative and bases is None):
            return UNRESOLVED_WRITE_HINT
        star = re.search(GLOB, t)
        for base in bases if relative and bases is not None else (None,):
            paths = [t]
            if star:
                head, slash, _ = t[:star.start()].rpartition("/")
                if (real := _resolved(head + slash, base)) is None or _outside(real, *fence):
                    return OUTSIDE_WRITE_HINT  # an outside prefix is never walked
                paths = list(islice(iglob(join(base or "", expanduser(t))), MAX_GLOB + 1)) or [t]
                if len(paths) > MAX_GLOB:
                    return UNRESOLVED_WRITE_HINT
            if any((real := _resolved(p, base)) is None or _outside(real, *fence) for p in paths):
                return OUTSIDE_WRITE_HINT
    return None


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
    if any(re.match(r"(--config-env=)?alias\.", o, re.IGNORECASE) for o in opts):
        return ALIAS_HINT
    if cmd[:2] == ["git", "config"]:
        return CONFIG_HINT if xargs else _config_rule(cmd[2:])
    if cmd[:2] == ["git", "remote"]:
        pos = [t for t in cmd[2:] if not t.startswith("-")]
        return REMOTE_HINT if xargs or (pos[:1] and pos[0] in ("add", "set-url", "rename")) else None
    return None


def _reject_rule(argv: list[str]) -> str | None:
    """The rewrite hint for a function definition, a persistent git config write, a remote change, an alias, or a
    write into a git directory; `None` when the command is fine."""
    if re.match(r"[\w.-]+\(\)|function$", argv[0]) or argv[1:2] == ["()"]:
        return FUNC_HINT
    prog = _program(argv)
    if prog is None:
        return WRAPPER_HINT
    if _writes_git_dir(prog[0]):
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
        if part in (".git", ".bare") or (part.endswith(".git") and _is_git_dir(here)):
            return True
    parent, name = os.path.split(real)
    return name in {"config", "config.worktree"} and _is_git_dir(parent)


def _is_git_dir(path: str) -> bool:
    return os.path.isfile(join(path, "HEAD")) and os.path.isdir(join(path, "objects"))


def _tool_rule(tool: str, args: str, mode: str, forbidden: list[str], deny: list[str],
               allow: list[list[str]]) -> tuple[str, str, str] | None:
    """Verdict for an MCP call by its full tool name and arguments; `None` lets it pass."""
    if why := _first(deny, tool, re.IGNORECASE):
        return DENY, "denied", why
    write = not re.search(TOOL_READ, tool)
    if _first([TOOL_FORBIDDEN, *forbidden], tool, re.IGNORECASE) or re.search(TOOL_ARGS_FORBIDDEN, args, re.IGNORECASE) \
            or (write and (re.search(TOOL_WRITE_FORBIDDEN, tool) or re.search(TOOL_ARGS_MAIN, args, re.IGNORECASE))):
        return STOP, "forbidden", f"tool {tool}"
    if mode == "allowlist" and [tool] not in allow:
        return STOP, "unlisted", f"tool {tool}"
    return None


def _redirect_rule(clean: str, bases: tuple[str, ...] | None, fence: tuple[str, list[str]] | None) -> str | None:
    """The hint when a redirect writes outside the fence or into a git directory; `None` when every target is fine."""
    redirects = redirect_targets(clean.replace("\\\n", " "))  # joined as `segments` joins; every unquoted `>`, glued or not
    outside = _write_rule(redirects, bases, fence) if fence is not None else None
    return outside or (GIT_DIR_HINT if any(re.search(GITISH, t) for t in redirects) else None)


class _Decider:
    """The state of one `decide` pass: the policy, the request, the fence, and the verdicts gathered so far."""

    def __init__(self, request: dict[str, Any], policy: object | None) -> None:
        self.request = request
        self.policy = policy
        self.mode = getattr(policy, "mode", "denylist")
        self.forbidden = BASE_FORBIDDEN + list(getattr(policy, "forbidden", []))
        self.deny = list(getattr(policy, "deny", []))
        self.allow = [list(p) for p in getattr(policy, "allow", [])]
        self.allowed_dirs = list(getattr(policy, "allowed_dirs", []))
        self.grant_for = getattr(policy, "grant_for", lambda _cwd, _argv: None)
        self.root, self.cwd = request.get("root"), request.get("cwd")
        self.fence = (realpath(self.root), [realpath(d) for d in self.allowed_dirs]) if self.root else None
        self.depth = request.get("_depth", 0)
        self.granted: list[str] = []
        self.rejected: tuple[str, str] | None = None

    def run(self) -> tuple[str, str, str]:
        """Decide the request: the checks on raw text and paths first, then each simple command."""
        if verdict := self._text_rule():
            return verdict
        if verdict := self._path_rule():
            return verdict
        if verdict := self._mcp_rule():
            return verdict
        if "command" not in self.request:
            return ONCE, "", "file tool"
        if self.depth > MAX_DEPTH:
            return REJECT, "rejected", DEPTH_HINT
        return self._command_pass()

    def _text_rule(self) -> tuple[str, str, str] | None:
        """The stop for unreadably long MCP arguments, secret text anywhere, or a working directory outside the worktree."""
        if len(self.request.get("args") or "") > MAX_TOOL_ARGS:
            return STOP, "forbidden", f"tool arguments over {MAX_TOOL_ARGS} characters"
        raw = self.request.get("command") or self.request.get("path") or self.request.get("args") or ""
        if why := _first(SECRET_TEXT, raw):
            return STOP, "forbidden", f"secret-text {why}"
        if self.cwd and _outside(self.cwd, self.root, self.allowed_dirs):
            return STOP, "outside", f"cwd {self.cwd}"
        return None

    def _path_rule(self) -> tuple[str, str, str] | None:
        """The verdict for the path a file tool edits or writes: outside the fence, or into a git directory."""
        request, allowed_dirs = self.request, self.allowed_dirs
        if "path" in request and request.get("tool") in {"edit", "write"}:
            real = _resolved(request["path"], self.cwd or self.root) if self.root else None
            if not self.root or real is None or _outside(real, realpath(self.root), [realpath(d) for d in allowed_dirs]):
                return STOP, "outside", f"write {request['path']}"
            if _git_dir_path(real, realpath(self.root)):
                return REJECT, "rejected", GIT_DIR_HINT
        return None

    def _mcp_rule(self) -> tuple[str, str, str] | None:
        """The verdict for an MCP call, or the pass a file tool gets for having no command to read."""
        tool = self.request.get("tool") or ""
        if "command" not in self.request and tool.startswith("mcp__"):
            layers = list(getattr(self.policy, "forbidden", []))
            if verdict := _tool_rule(tool, self.request.get("args") or "", self.mode, layers, self.deny, self.allow):
                return verdict
        if "command" not in self.request:
            return ONCE, "", "file tool"
        return None

    def _command_pass(self) -> tuple[str, str, str]:
        """Decide each simple command of the request, keeping the first reject and every grant that carried one."""
        parts, bodies, verdict = self._parse()
        if verdict:
            return verdict
        if verdict := self._body_rule(bodies):
            return verdict
        start = self.request.get("_bases", (self.cwd or self.root,) if self.root else None)
        bases_at = _bases(parts, start)
        clean = strip_heredocs(self.request["command"])
        if hint := _redirect_rule(clean, bases_at[-1], self.fence):
            self.rejected = ("rejected", hint)
        for inner in _substitutions(clean):
            if inner and (verdict := self._nested(inner, bases_at[-1])):
                return verdict
        for n, argv in enumerate(parts):
            if verdict := self._segment(argv, n, bases_at):
                return verdict
        if self.rejected:
            return REJECT, *self.rejected
        if self.granted:
            return ONCE, "grant", ",".join(self.granted)
        return ONCE, "", f"{len(parts)} segment(s)"

    def _parse(self) -> tuple[list[list[str]], list[str], tuple[str, str, str] | None]:
        """The command's segments and here-document bodies, or the verdict that refuses to read its syntax."""
        try:
            bodies: list[str] = []
            parts = segments(self.request["command"], bodies)
        except Unparsable as e:
            if why := _rough_rule(self.request["command"], self.forbidden):  # a forbidden command must not hide in bad syntax
                return [], [], (STOP, "forbidden", f"in unreadable command: {why}")
            return [], [], (REJECT, "unparsable", str(e))  # the detail says how to rewrite it
        return parts, bodies, None

    def _body_rule(self, bodies: list[str]) -> tuple[str, str, str] | None:
        """The stop for a forbidden command in a here-document body, read joined as a shell reads it and line by line."""
        for text in ["\n".join(bodies).replace("\\\n", ""), *bodies] if bodies else []:  # backstop: both readings
            try:
                for argv in segments(text):
                    if why := _segment_rule(argv, self.forbidden):
                        return STOP, "forbidden", f"here-document body: {why}"
            except Unparsable:
                if why := _rough_rule(text, self.forbidden):
                    return STOP, "forbidden", f"here-document body: {why}"
        return None

    def _nested(self, inner: str, bases: tuple[str, ...] | None) -> tuple[str, str, str] | None:
        """Decide a shell string as a command of its own; a stop or deny ends the request, a reject is kept."""
        verdict, kind, detail = decide({**self.request, "command": inner, "_depth": self.depth + 1,
                                        "_bases": bases}, self.policy)
        if verdict == REJECT:
            self.rejected = self.rejected or (kind, detail)
        elif kind == "grant":
            self.granted.extend(detail.split(","))
        return (verdict, kind, detail) if verdict in (STOP, DENY) else None

    def _write_reject(self, prog: tuple[list[str], list[str], bool] | None, bases: tuple[str, ...] | None) -> None:
        """Keep the hint when this command writes outside the fence: before the grant check, so a grant never
        lifts a segment's own write."""
        if not (self.root and self.fence is not None) or self.rejected:
            return
        cmd = prog[0] if prog else []
        targets = _write_targets(cmd)
        targets += [t for t in _args(cmd) if cmd[0] in MAKERS and not t.startswith("-")] if cmd else []
        if hint := _write_rule(targets, bases, self.fence):
            self.rejected = ("rejected", hint)

    def _unlisted(self, argv: list[str]) -> bool:
        """Whether allowlist mode lists no rule whose prefix this command's argv matches."""
        return self.mode == "allowlist" and not any(argv[: len(p)] == p for p in self.allow)

    def _blocked(self, argv: list[str], why: str | None, text: str) -> tuple[str, str, str] | None:
        """The stop for a forbidden or unlisted command, unless a grant covers it and the pass goes on."""
        if grant := self.grant_for(self.cwd, argv):
            self.granted.append(str(grant.get("id") if isinstance(grant, dict) else
                                   getattr(grant, "id", grant)))
            return None
        return STOP, "forbidden" if why else "unlisted", why or text

    def _tail(self, argv: list[str], prog: tuple[list[str], list[str], bool] | None,
              n: int, bases_at: list[tuple[str, ...] | None]) -> tuple[str, str, str] | None:
        """Decide what a nested shell string runs, then keep the rewrite hint the command itself carries."""
        nested_cmd = _nested(prog[0]) if prog and prog[0] else None
        if nested_cmd is not None and (verdict := self._nested(nested_cmd, bases_at[n])):
            return verdict
        if not self.rejected and (hint := _reject_rule(argv)):  # a later forbidden segment still stops
            self.rejected = ("rejected", hint)
        return None

    def _segment(self, argv: list[str], n: int, bases_at: list[tuple[str, ...] | None]) -> tuple[str, str, str] | None:
        """The verdict for one simple command: outside, denied, forbidden, unlisted, or nested; else `None`."""
        text = " ".join(argv).translate(NEWLINES)
        if argv[0] in {"cd", "pushd"} and len(argv) > 1 and _outside(argv[1], self.root, self.allowed_dirs):
            return STOP, "outside", f"cd {argv[1]}"
        if why := _first(self.deny, text):
            return DENY, "denied", why
        prog = _program(argv)
        self._write_reject(prog, bases_at[n])
        why = _segment_rule(argv, self.forbidden)
        unlisted = self._unlisted(argv)
        if why or unlisted:
            return self._blocked(argv, why, text)
        return self._tail(argv, prog, n, bases_at)


def decide(request: dict[str, Any], policy: object | None = None) -> tuple[str, str, str]:
    """Return `(verdict, kind, detail)` for one normalized request.

    `request` holds `harness`, `label`, `cwd`, optional `root` (the worktree), `tool`, and either
    `command` (shell), `path` (file tools), or `args` (an MCP call's arguments as JSON). `policy`
    is any object with optional attributes `mode` ("denylist" or "allowlist"), `forbidden`,
    `deny`, `allow` (argv prefixes),
    `allowed_dirs`, and `grant_for(cwd, argv)`; `None` means the built-in denylist alone.
    `detail` names the pattern that decided. A pass that needed a grant returns kind `grant`
    with the grant ids in `detail`, for the audit log.
    """
    return _Decider(request, policy).run()
