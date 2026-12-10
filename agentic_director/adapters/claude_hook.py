"""Claude Code PreToolUse hook: let routine tool calls through once, ask the human otherwise.

Reads the hook event JSON on stdin and prints a PreToolUse decision:
  once -> "allow" (this one call only), stop -> "ask" (the normal prompt, with the reason),
  deny and reject -> "deny" (the reason reaches the model, which rewrites the command). It never widens a permission rule and never answers "always".
Any internal error is an "ask", so a broken watchdog hands the call back to the human.

Environment: AGENTIC_DIRECTOR_CONFIG (project TOML, required), AGENTIC_DIRECTOR_GRANTS (optional),
AGENTIC_DIRECTOR_LOG (JSONL, default ~/.local/state/agent-watchdog/claude-hook.jsonl).
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

from agentic_director.decision_log import append_log, log_entry
from agentic_director.engine import STOP, decide
from agentic_director.policy import Policy, load_policy

VERDICT = {"once": "allow", "stop": "ask", "deny": "deny", "reject": "deny"}
# Claude tool name -> the engine's tool kind; the engine stops edits and writes outside the root.
PATH_TOOLS = {"Read": "read", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}


def label_for(policy: Policy, cwd: str) -> str | None:
    """The target whose worktree root contains cwd, longest root first."""
    roots = sorted(policy.worktrees.items(), key=lambda kv: -len(kv[1]))
    return next((label for label, root in roots
                 if cwd == root or cwd.startswith(root.rstrip("/") + "/")), None)


def request_for(event: dict[str, Any], label: str | None, root: str | None) -> dict[str, Any]:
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


def handle(event: dict[str, Any], policy: Policy) -> dict[str, Any]:
    label = label_for(policy, event.get("cwd", ""))
    req = request_for(event, label, policy.worktree_for(label) if label else None)
    if label is None:  # no worktree root to check against: the human decides
        return {"request": req, "verdict": STOP, "kind": "unknown-target", "detail": f"cwd {req['cwd']}"}
    verdict, kind, detail = decide(req, policy)
    return {"request": req, "verdict": verdict, "kind": kind, "detail": detail}


def output(verdict: str, reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": VERDICT[verdict],
                                   "permissionDecisionReason": f"agentic-director: {reason}"}}


def main(_argv: list[str] | None = None) -> None:  # _argv is ignored: the hook reads stdin and the environment
    log = Path(os.environ.get("AGENTIC_DIRECTOR_LOG",
                              "~/.local/state/agent-watchdog/claude-hook.jsonl")).expanduser()
    try:
        event = json.load(sys.stdin)
        policy = load_policy(os.environ["AGENTIC_DIRECTOR_CONFIG"], os.environ.get("AGENTIC_DIRECTOR_GRANTS"))
        result = handle(event, policy)
    except Exception as e:  # noqa: BLE001 - fail closed to the human prompt
        result = {"request": None, "verdict": "stop", "kind": "watchdog-error", "detail": repr(e)}
    try:
        append_log(log, log_entry(result))
    except Exception as e:  # noqa: BLE001 - a log failure never changes the decision
        print(f"agentic-director: log not written ({type(e).__name__})", file=sys.stderr)
    print(json.dumps(output(result["verdict"], f"{result['kind'] or 'approved'} {result['detail']}")))


if __name__ == "__main__":
    main()
