#!/usr/bin/env python3
"""Agent watchdog (OpenCode adapter): approve routine permission prompts once, stop on anything else.

Usage: watchdog.py CONFIG.toml [--slice SECONDS]

Polls an OpenCode server for each configured target directory. A permission prompt is answered
`once` unless it matches a forbidden pattern; it is never answered `always`. The process exits
with a single `STOP <kind> ...` line when a human or the director must act:

  STOP forbidden            a permission prompt matched a forbidden pattern (left pending)
  STOP question             the agent asked a question (left unanswered)
  STOP idle                 the server shows the session idle past idle_stop_seconds:
                            its turn ended, usually waiting for an instruction
  STOP server-unreachable   the OpenCode server did not answer three tries in a row (30s each)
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

# Escalated regardless of configuration. Matched against the prompt's patterns and permission.
BASE_FORBIDDEN = [
    r"--no-verify|--no-gpg-sign",
    r"git\s+push.*(--force|\s-f\b|\s\+|\bmain\b|\bmaster\b)",
    r"git\s+merge(?![-\w])|/merge\b",
    r"git\s+tag\s+(-[afsd]\b|[^-\s])|git\s+push\s+.*(--tags|refs/tags)",
    r"\.env\b|\.pem\b|\.key\b|\bid_\w*|credentials|settings\.local\.json",
    r"(^|[;&|]\s*|\s)env(\s*$|\s+[^-\s])|printenv|_TOKEN\b|_API_KEY\b",
    r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f|rm\s+-[a-zA-Z]*f[a-zA-Z]*r",
]
# A recursive force-remove is routine only under these scratch locations.
SAFE_RM = r"/tmp/opencode|(^|\s|/)build/|/build\b"

STOP_EXIT = 10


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


def forbidden(text: str, patterns: list[str]) -> str | None:
    for pat in patterns:
        if re.search(pat, text):
            if pat.startswith("rm") and re.search(SAFE_RM, text):
                continue
            return pat
    return None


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
    cfg = tomllib.loads(Path(sys.argv[1]).read_text())
    slice_s = int(sys.argv[sys.argv.index("--slice") + 1]) if "--slice" in sys.argv else 480

    server = cfg.get("server", "http://localhost:4096").rstrip("/")
    poll = cfg.get("poll_seconds", 15)
    idle_stop = cfg.get("idle_stop_seconds", 180)
    min_free = cfg.get("min_free_gb", 5)
    disk_paths = cfg.get("disk_paths", [str(Path.home())])
    max_unpublished = cfg.get("max_unpublished_lines", 700)
    unpublished_every = cfg.get("unpublished_check_seconds", 300)
    unpublished_exclude = cfg.get("unpublished_exclude", [])
    next_unpublished = 0.0
    patterns = BASE_FORBIDDEN + cfg.get("extra_forbidden", [])
    targets = cfg["target"]
    log = Path(cfg.get("log", Path.home() / ".local/state/agent-watchdog/approvals.log")).expanduser()
    log.parent.mkdir(parents=True, exist_ok=True)

    approvals = {t["label"]: 0 for t in targets}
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

        for t in targets:
            label, directory = t["label"], t["directory"]
            try:
                questions = get(server, "/question", directory)
                prompts = get(server, "/permission", directory)
                status = get(server, "/session/status", directory)
            except Exception as e:  # noqa: BLE001 - any failure means the server is not usable
                stop("server-unreachable", f"label={label} error={e}")

            if questions:
                stop("question", f"label={label} {json.dumps(questions)[:1500]}")

            for p in prompts:
                pats = p.get("patterns") or []
                why = forbidden(" ".join(pats + [p.get("permission", "")]), patterns)
                if why:
                    stop("forbidden", f"label={label} id={p['id']} patterns={pats} matched={why}")
                try:
                    reply_once(server, directory, p["id"])
                except Exception as e:  # noqa: BLE001 - a still-pending prompt reappears next poll
                    print(f"reply-failed {label} {p['id']} {e}", flush=True)
                    continue
                approvals[label] += 1
                first = (pats or [""])[0]
                with log.open("a") as f:
                    f.write(f"{time.strftime('%F %T')} {label} once {p['id']} {first}\n")
                print(f"approved {label} {p['id']} {first}", flush=True)

            # Only the server's status is evidence; a TUI spinner can outlive a dead session.
            if status == {}:
                since = idle_since.setdefault(label, time.time())
                if time.time() - since >= idle_stop:
                    stop("idle", f"label={label} idle_for={int(time.time() - since)}s")
            else:
                idle_since.pop(label, None)

        time.sleep(poll)

    print(f"SLICE END approvals={approvals}", flush=True)


if __name__ == "__main__":
    main()
