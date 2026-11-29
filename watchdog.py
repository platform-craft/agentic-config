#!/usr/bin/env python3
"""Agent watchdog (OpenCode adapter): approve routine permission prompts once, stop on anything else.

Usage: watchdog.py CONFIG.toml [--slice SECONDS]

Polls an OpenCode server for each OpenCode target directory (`harness` missing or "opencode").
Claude Code and Codex targets are watched by agentic_watchdog/liveness/herdr.py; disk and unpublished
checks cover every target. A permission prompt is answered `once` unless the layered policy stops
or denies it; it is never answered `always`. The process exits with a single `STOP <kind> ...` line when a human or the director must act:

  STOP forbidden            a permission prompt matched a forbidden pattern (left pending)
  STOP denied               a prompt matched a `deny` pattern (left pending)
  STOP unlisted             allowlist mode: a command matched no `allow` prefix (left pending)
  STOP outside              a cwd, `cd` target or written path is outside the worktree
  STOP unparsable           a shell command could not be tokenized
  STOP question             the agent asked a question (left unanswered)
  STOP idle                 the server shows the session idle past idle_stop_seconds:
                            its turn ended, usually waiting for an instruction
  STOP server-unreachable   the OpenCode server did not answer three tries in a row (30s each)
  STOP reply-failed         a permission reply failed REPLY_FAIL_BUDGET times for one prompt
  STOP policy               the configuration is not a valid policy
  STOP disk                 free space under a watched path fell below min_free_gb
  STOP unpublished          a target worktree holds more than max_unpublished_lines changed lines
                            that are not on its pushed branch (0 disables the check)

A slice that ends without a stop prints `SLICE END ...` and exits 0. STOP exits 10.
Standard library only (Python 3.11+ for tomllib). See docs/usage.md.
"""

import fnmatch
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agentic_watchdog.engine import ONCE, decide  # noqa: E402
from agentic_watchdog.liveness import harness_of, non_negative, require_idle_within_slice  # noqa: E402
from agentic_watchdog.policy import load_policy  # noqa: E402

STOP_EXIT = 10
REPLY_FAIL_BUDGET = 3  # failed replies to one prompt before the run stops


def stop(kind: str, detail: str) -> None:
    print(f"STOP {kind} {detail}", flush=True)
    sys.exit(STOP_EXIT)


def get(server: str, path: str, directory: str, attempts: int = 3):
    query = urllib.parse.urlencode({"directory": directory})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(f"{server}{path}?{query}", timeout=30) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001 - one slow answer is not an outage
            if attempt == attempts - 1:
                raise
            time.sleep(5)


def reply_once(server: str, directory: str, pid: str) -> None:
    query = urllib.parse.urlencode({"directory": directory})
    req = urllib.request.Request(
        f"{server}/permission/{pid}/reply?{query}",
        data=json.dumps({"reply": "once"}).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10):
        pass


def opencode_request(prompt: dict, label: str, directory: str, root: str | None = None) -> dict:
    """Normalize an OpenCode permission prompt into the engine's request shape."""
    meta = prompt.get("metadata") or {}
    pats = prompt.get("patterns") or []
    req = {"harness": "opencode", "label": label, "cwd": meta.get("workdir") or directory,
           "root": root or directory, "tool": prompt.get("permission", "")}
    if req["tool"] == "bash":
        req["command"] = meta.get("command") or "\n".join(pats)
    else:
        req["path"] = meta.get("filepath") or (pats[0] if pats else "")
    return req


def unpublished_lines(directory: str, exclude: list[str]) -> int:
    """Changed lines in the worktree that are not on its pushed branch, untracked files included.

    Paths matching an `exclude` glob (generated files, for example) are not counted.

    The base is the branch's upstream, or its merge base with origin's default branch when it has
    none. Read-only: never touches the index.
    """

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True,
                              check=True, timeout=60).stdout

    try:
        base = git("rev-parse", "@{upstream}").strip()
    except subprocess.CalledProcessError:
        base = git("merge-base", "HEAD", "origin/HEAD").strip()
    total = 0
    for line in git("diff", "--numstat", base).splitlines():
        added, deleted, name = line.split("\t", 2)
        if added != "-" and not any(fnmatch.fnmatch(name, g) for g in exclude):
            total += int(added) + int(deleted)
    for name in git("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        path = Path(directory) / name
        if name and path.is_file() and not any(fnmatch.fnmatch(name, g) for g in exclude):
            try:
                total += path.read_bytes().count(b"\n")
            except OSError:
                continue
    return total


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    try:
        cfg = tomllib.loads(Path(sys.argv[1]).read_text())
        policy = load_policy(sys.argv[1])
        targets = cfg["target"]
        # Claude Code and Codex targets are watched by liveness/herdr.py; polling them here reports a false idle.
        polled = [t for t in targets if harness_of(t) == "opencode"]
        slice_s = int(sys.argv[sys.argv.index("--slice") + 1]) if "--slice" in sys.argv else 480
        server = cfg.get("server", "http://localhost:4096").rstrip("/")
        poll = non_negative(cfg, "poll_seconds", 15, float)
        idle_stop = non_negative(cfg, "idle_stop_seconds", 180, float)
        min_free = non_negative(cfg, "min_free_gb", 5, float)
        disk_paths = cfg.get("disk_paths", [str(Path.home())])
        require_idle_within_slice(idle_stop, slice_s)
        max_unpublished = non_negative(cfg, "max_unpublished_lines", 700, int)
        unpublished_every = non_negative(cfg, "unpublished_check_seconds", 300, float)
        unpublished_exclude = cfg.get("unpublished_exclude", [])
        for name, value in (("disk_paths", disk_paths), ("unpublished_exclude", unpublished_exclude)):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{name}: expected a list of strings")
        approvals = {t["label"]: 0 for t in polled}
        log = Path(cfg.get("log", Path.home() / ".local/state/agent-watchdog/approvals.log")).expanduser()
        log.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa: BLE001 - process boundary: a bad policy or setting is a stop
        stop("policy", f"error={e!r}")
    next_unpublished = 0.0
    reply_failures: dict[tuple[str, str], int] = {}
    idle_since: dict[str, float] = {}
    deadline = time.time() + slice_s

    while time.time() < deadline:
        for path in disk_paths:
            free_gb = shutil.disk_usage(path).free / 2**30
            if free_gb < min_free:
                stop("disk", f"path={path} free={free_gb:.1f}G min={min_free}G")

        if max_unpublished and time.time() >= next_unpublished:
            next_unpublished = time.time() + unpublished_every
            for t in targets:
                try:
                    lines = unpublished_lines(t["directory"], unpublished_exclude)
                except (subprocess.SubprocessError, OSError) as e:
                    print(f"unpublished-check-failed {t['label']} {e}", flush=True)
                    continue
                if lines > max_unpublished:
                    stop("unpublished", f"label={t['label']} lines={lines} max={max_unpublished}")

        for t in polled:
            label, directory = t["label"], t["directory"]
            try:
                questions = get(server, "/question", directory)
                prompts = get(server, "/permission", directory)
                status = get(server, "/session/status", directory)
            except Exception as e:  # noqa: BLE001 - any failure means the server is not usable
                stop("server-unreachable", f"label={label} error={e}")
            if not (isinstance(prompts, list) and all(isinstance(p, dict) and isinstance(p.get("id"), str)
                                                      for p in prompts)):
                stop("server-unreachable", f"label={label} error=malformed permission list")

            if questions:
                stop("question", f"label={label} {json.dumps(questions)[:1500]}")

            # A count only means something while its prompt stays pending.
            pending = {(label, p["id"]) for p in prompts}
            for key in [k for k in reply_failures if k[0] == label and k not in pending]:
                del reply_failures[key]
            for p in prompts:
                pats = p.get("patterns") or []
                verdict, kind, why = decide(opencode_request(p, label, directory, policy.worktree_for(label)), policy)
                if verdict != ONCE:
                    stop(kind or "forbidden", f"label={label} id={p['id']} patterns={pats} matched={why}")
                try:
                    reply_once(server, directory, p["id"])
                except Exception as e:  # noqa: BLE001 - a still-pending prompt reappears next poll
                    key = (label, p["id"])
                    n = reply_failures[key] = reply_failures.get(key, 0) + 1
                    print(f"reply-failed {label} {p['id']} {e}", flush=True)
                    if n >= REPLY_FAIL_BUDGET:
                        stop("reply-failed", f"label={label} id={p['id']} failures={n} error={e}")
                    continue
                reply_failures.pop((label, p["id"]), None)
                approvals[label] += 1
                first = (pats or [""])[0]
                with log.open("a") as f:
                    f.write(f"{time.strftime('%F %T')} {label} once {p['id']} {first}\n")
                print(f"approved {label} {p['id']} {first}", flush=True)

            # Only the server's status is evidence; a TUI spinner can outlive a dead session.
            if status == {}:
                since = idle_since.setdefault(label, time.time())
                if idle_stop and time.time() - since >= idle_stop:
                    stop("idle", f"label={label} idle_for={int(time.time() - since)}s")
            else:
                idle_since.pop(label, None)

        time.sleep(poll)

    if reply_failures:
        stop("reply-failed", f"pending={sorted(reply_failures)} failures={reply_failures}")
    print(f"SLICE END approvals={approvals}", flush=True)


if __name__ == "__main__":
    main()
