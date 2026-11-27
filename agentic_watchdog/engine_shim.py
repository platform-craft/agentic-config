"""TEMPORARY stand-in for agentic_watchdog/engine.py, which the core owns.

It exposes the engine's names (BASE_FORBIDDEN, segments, decide) so the Claude hook can run before
the core split lands. Delete this file and import from .engine once engine.py merges; do not grow
it. The rules it follows are the agreed ones:

- Raw-text checks run first and no grant overrides them: a secret-looking path anywhere in the
  request, and a cwd or `cd` target outside the target's worktree root.
- A command gets `once` only when every segment passes. A `deny`-listed segment is `deny`. A
  forbidden segment is `stop` unless a grant covers that exact segment. In allowlist mode an
  unmatched segment is `stop`.
"""

import os
import re
import shlex

from watchdog import BASE_FORBIDDEN, SAFE_RM

SECRET_PATH = BASE_FORBIDDEN[4]
SEPARATORS = {";", "&&", "||", "|", "&", "|&", ";;"}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2\s*$", re.S | re.M)


def segments(command: str) -> list[list[str]] | None:
    """Split a shell command into simple commands. None when it cannot be parsed."""
    command = HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], command).replace("\n", " ; ")
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    out, cur = [], []
    try:
        for tok in lex:
            if tok in SEPARATORS:
                if cur:
                    out.append(cur)
                cur = []
            else:
                cur.append(tok)
    except ValueError:
        return None
    if cur:
        out.append(cur)
    return out


def _outside(path: str, cwd: str, root: str) -> bool:
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    root = os.path.normpath(root)
    return full != root and not full.startswith(root + os.sep)


def decide(request: dict, policy) -> tuple[str, str, str]:
    """(verdict, kind, detail); verdict is once, stop, or deny. Never always."""
    cwd = request.get("cwd") or ""
    root = policy.worktree_for(request.get("label") or "")
    raw = " ".join([request.get("command") or "", request.get("path") or "", *request.get("patterns", [])])
    if re.search(SECRET_PATH, raw):
        return "stop", "secret-path", SECRET_PATH
    if root is None:
        return "stop", "unknown-target", f"label={request.get('label')} cwd={cwd}"
    if _outside(cwd, cwd, root):
        return "stop", "outside-worktree", f"cwd={cwd} root={root}"
    if request.get("path") and _outside(request["path"], cwd, root):
        return "stop", "outside-worktree", f"path={request['path']} root={root}"
    if request.get("command") is None:
        return "once", "approved", f"tool={request.get('tool')}"

    segs = segments(request["command"])
    if segs is None:
        return "stop", "unparsable", "shell quoting did not parse"
    used = []
    for seg in segs:
        if seg[0] == "cd" and len(seg) > 1 and _outside(seg[1], cwd, root):
            return "stop", "outside-worktree", f"cd {seg[1]} root={root}"
        if policy.denied(seg):
            return "deny", "denied", " ".join(seg)
        text = " ".join(seg)
        hit = next((p for p in policy.forbidden if re.search(p, text)
                    and not (p.startswith("rm") and re.search(SAFE_RM, text))), None)
        grant = policy.grant_for(cwd, seg)
        if hit and not grant:
            return "stop", "forbidden", hit
        if policy.mode == "allowlist" and not hit and not grant and not policy.allowed(seg):
            return "stop", "unlisted", text
        if grant:
            used.append(grant.id)
    return "once", "approved", "grants=" + ",".join(used) if used else "rules"
