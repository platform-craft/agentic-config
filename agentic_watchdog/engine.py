"""Decide one permission request: approve it once, stop for the director, or deny it.

`decide` never returns "always". Rules match each simple command's argv (see `shell.segments`),
so text inside here-documents and quoted arguments is not mistaken for a command. Two checks stay
on raw text because a clean argv can hide them: references to secret-looking paths or credential
variables (a here-document fed to an interpreter is dropped from argv), and a working directory
outside the unit's worktree.
"""

import re
from os.path import abspath, expanduser, normpath

from .shell import Unparsable, segments

ONCE, STOP, DENY = "once", "stop", "deny"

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


def _first(patterns: list[str], text: str, flags: int = 0) -> str | None:
    return next((p for p in patterns if re.search(p, text, flags)), None)


def _outside(path: str, root: str | None, allowed: list[str]) -> bool:
    if not root or not path.startswith(("/", "~")):
        return False
    path = normpath(abspath(expanduser(path)))
    return not any(path == d or path.startswith(d.rstrip("/") + "/") for d in [root, *allowed])


def _segment_rule(argv: list[str], forbidden: list[str]) -> str | None:
    text = " ".join(argv)
    if argv[:2] == ["git", "merge"]:
        return None if re.search(MERGE_ALLOWED, text) else "git merge (not origin/main)"
    why = _first(forbidden, text)
    if why == RM_RF:
        targets = [a for a in argv[1:] if not a.startswith("-")]
        if targets and all(re.search(SAFE_RM_TARGET, t) and ".." not in t.split("/") for t in targets):
            return _first([p for p in forbidden if p != RM_RF], text)
    return why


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
    if "path" in request and _outside(request["path"], root, allowed_dirs) \
            and request.get("tool") in {"edit", "write"}:
        return STOP, "outside", f"write {request['path']}"
    tool = request.get("tool") or ""
    if "command" not in request and tool.startswith("mcp__"):
        layers = list(getattr(policy, "forbidden", []))
        if verdict := _tool_rule(tool, request.get("args") or "", mode, layers, deny, allow):
            return verdict
    if "command" not in request:
        return ONCE, "", "file tool"

    granted: list[str] = []
    try:
        parts = segments(request["command"])
    except Unparsable as e:
        return STOP, "unparsable", str(e)
    for argv in parts:
        text = " ".join(argv)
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
    if granted:
        return ONCE, "grant", ",".join(granted)
    return ONCE, "", f"{len(parts)} segment(s)"
