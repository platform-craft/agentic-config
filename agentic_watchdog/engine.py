"""Decide one permission request: approve it once, stop for the director, or deny it.

`decide` never returns "always". Rules match each simple command's argv (see `shell.segments`),
so text inside here-documents and quoted arguments is not mistaken for a command. Two checks stay
on raw text because a clean argv can hide them: references to secret-looking paths or credential
variables, and a working directory outside the unit's worktree.
"""

import re
from os.path import abspath, expanduser, normpath

from .shell import Unparsable, segments

ONCE, STOP, DENY = "once", "stop", "deny"

# Matched against each simple command, joined with spaces. Always applied; layers only add.
BASE_FORBIDDEN = [
    r"--no-verify|--no-gpg-sign",
    r"^git push\b.*(--force|\s-f\b|\s\+|\bmain\b|\bmaster\b)",
    r"^git tag\s+(-[afsd]\b|[^-\s])|^git push\b.*(--tags|refs/tags)",
    r"^(env|printenv)(\s|$)|^export -p\b|^set$",
    r"^rm\s+-[a-zA-Z]*(r[a-zA-Z]*f|f[a-zA-Z]*r)",
]
# A merge is routine only when it pulls the default branch into the current one.
MERGE_ALLOWED = r"^git merge (--no-edit |--ff-only )*origin/(main|master)$"
# A recursive force-remove is routine only when every target is under a build directory.
SAFE_RM_TARGET = r"^(\./)?([\w.-]+/)*build/\S+"

# Raw text: secret-looking paths and credential variables, wherever they appear.
SECRET_TEXT = [
    r"(^|[\s/\"'=])\.env(\.\w+)?\b",
    r"\.(pem|key|p12)\b",
    r"(^|/)\.?(ssh|gnupg)/|\bid_(rsa|ed25519|ecdsa)\b",
    r"settings\.local\.json",
    r"\$\{?\w*(_TOKEN|_API_KEY|_SECRET|PASSWORD)\b",
]


def _first(patterns: list[str], text: str) -> str | None:
    return next((p for p in patterns if re.search(p, text)), None)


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
    if why == BASE_FORBIDDEN[4]:
        targets = [a for a in argv[2:] if not a.startswith("-")]
        if targets and all(re.search(SAFE_RM_TARGET, t) for t in targets):
            return None
    return why


def decide(request: dict, policy=None) -> tuple[str, str, str]:
    """Return `(verdict, kind, detail)` for one normalized request.

    `request` holds `harness`, `label`, `cwd`, optional `root` (the worktree), `tool`, and either
    `command` (shell) or `path` (file tools). `policy` is any object with optional attributes
    `mode` ("denylist" or "allowlist"), `forbidden`, `deny`, `allow` (argv prefixes),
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

    raw = request.get("command") or request.get("path") or ""
    if why := _first(SECRET_TEXT, raw):
        return STOP, "forbidden", f"secret-text {why}"
    if cwd and _outside(cwd, root, allowed_dirs):
        return STOP, "outside", f"cwd {cwd}"
    if "path" in request and _outside(request["path"], root, allowed_dirs) \
            and request.get("tool") in {"edit", "write"}:
        return STOP, "outside", f"write {request['path']}"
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
