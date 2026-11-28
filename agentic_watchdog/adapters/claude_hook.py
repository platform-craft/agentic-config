"""Claude Code PreToolUse hook: let routine tool calls through once, ask the human otherwise.

Reads the hook event JSON on stdin and prints a PreToolUse decision:
  once -> "allow" (this one call only), stop -> "ask" (the normal prompt, with the reason),
  deny -> "deny". It never widens a permission rule and never answers "always".
Any internal error is an "ask", so a broken watchdog hands the call back to the human.

Environment: AGENTIC_WATCHDOG_CONFIG (project TOML, required), AGENTIC_WATCHDOG_GRANTS (optional),
AGENTIC_WATCHDOG_LOG (JSONL, default ~/.local/state/agent-watchdog/claude-hook.jsonl).
"""

import json
import os
import sys
import time
from pathlib import Path

from agentic_watchdog.engine import STOP, decide
from agentic_watchdog.policy import load_policy

VERDICT = {"once": "allow", "stop": "ask", "deny": "deny"}
# Claude tool name -> the engine's tool kind; the engine stops edits and writes outside the root.
PATH_TOOLS = {"Read": "read", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}


def label_for(policy, cwd: str) -> str | None:
    """The target whose worktree root contains cwd, longest root first."""
    roots = sorted(policy.worktrees.items(), key=lambda kv: -len(kv[1]))
    return next((label for label, root in roots
                 if cwd == root or cwd.startswith(root.rstrip("/") + "/")), None)


def request_for(event: dict, label: str | None, root: str | None) -> dict:
    tool, args = event.get("tool_name", ""), event.get("tool_input") or {}
    req = {"harness": "claude", "label": label, "cwd": event.get("cwd", ""), "root": root,
           "tool": PATH_TOOLS.get(tool, tool.lower())}
    if tool == "Bash":
        req["command"] = args.get("command", "")
    elif tool in PATH_TOOLS:
        req["path"] = args.get("file_path") or args.get("notebook_path") or ""
    elif tool.startswith("mcp__"):  # sorted JSON, so the engine reads the arguments as text
        req["args"] = json.dumps(args, sort_keys=True)
    return req


def handle(event: dict, policy) -> dict:
    label = label_for(policy, event.get("cwd", ""))
    req = request_for(event, label, policy.worktree_for(label) if label else None)
    if label is None:  # no worktree root to check against: the human decides
        return {"request": req, "verdict": STOP, "kind": "unknown-target", "detail": f"cwd {req['cwd']}"}
    verdict, kind, detail = decide(req, policy)
    return {"request": req, "verdict": verdict, "kind": kind, "detail": detail}


def output(verdict: str, reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": VERDICT[verdict],
                                   "permissionDecisionReason": f"agentic-watchdog: {reason}"}}


def main() -> None:
    log = Path(os.environ.get("AGENTIC_WATCHDOG_LOG",
                              "~/.local/state/agent-watchdog/claude-hook.jsonl")).expanduser()
    try:
        event = json.load(sys.stdin)
        policy = load_policy(os.environ["AGENTIC_WATCHDOG_CONFIG"], os.environ.get("AGENTIC_WATCHDOG_GRANTS"))
        result = handle(event, policy)
    except Exception as e:  # noqa: BLE001 - fail closed to the human prompt
        result = {"request": None, "verdict": "stop", "kind": "watchdog-error", "detail": repr(e)}
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(json.dumps({"time": time.strftime("%FT%T%z"), **result}) + "\n")
    except OSError:
        pass
    print(json.dumps(output(result["verdict"], f"{result['kind'] or 'approved'} {result['detail']}")))


if __name__ == "__main__":
    main()
