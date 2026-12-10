#!/usr/bin/env python3
"""Agent watchdog (OpenCode adapter): approve routine permission prompts once, stop on anything else.

Usage: agentic-director watch CONFIG.toml [--slice SECONDS]

Polls an OpenCode server for each OpenCode target directory (`harness` missing or "opencode").
Claude Code and Codex targets are watched by the `herdr` command; disk and unpublished
checks cover every target. A permission prompt is answered `once` unless the layered policy stops
or denies it; it is never answered `always`. The process exits with a single `STOP <kind> ...` line when a human or the director must act:

  STOP forbidden            a permission prompt matched a forbidden pattern (left pending)
  STOP denied               a prompt matched a `deny` pattern (left pending)
  STOP unlisted             allowlist mode: a command matched no `allow` prefix (left pending)
  STOP outside              a cwd, `cd` target or written path is outside the worktree
  STOP unparsable           a session had REJECT_BUDGET unreadable shell commands in a row,
                            or more than REJECT_CAP in one run
  STOP rejected             the same, for commands the engine rejects with a rewrite hint
  STOP question             the agent asked a question (left unanswered)
  STOP idle                 the server shows the session idle past idle_stop_seconds:
                            its turn ended, usually waiting for an instruction
  STOP server-unreachable   the OpenCode server did not answer three tries in a row (30s each)
  STOP reply-failed         a permission reply failed REPLY_FAIL_BUDGET times for one prompt
  STOP policy               the configuration is not a valid policy
  STOP disk                 free space under a watched path fell below min_free_gb
  STOP unpublished          a target worktree holds more than max_unpublished_lines changed lines
                            that are not on its pushed branch (0 disables the check)
  STOP unpublished-check-failed  the unpublished check failed (git error, timeout, unreadable path) for one target
  STOP unpublished-no-base  a branch with no upstream has neither origin/HEAD nor
                            origin/<default_branch>, so unpublished work cannot be measured

An unreadable shell command (unbalanced quotes, a `case` inside `$(...)`, and so on) is not a stop.
It is rejected with a message that says how to rewrite it, so the agent retries. A reject also
rejects the session's other pending requests, so a stop that names one of them is reported but
nothing is left pending for it. A forbidden command inside unreadable text is still a stop.

A slice that ends without a stop prints `SLICE END ...` and exits 0. STOP exits 10.
Standard library only (Python 3.11+ for tomllib). See docs/usage.md.
"""

import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, NoReturn, overload

from agentic_director.decision_log import append_log, log_entry
from agentic_director.engine import ONCE, REJECT, decide
from agentic_director.liveness import (
    harness_of,
    non_negative,
    require_idle_within_slice,
)
from agentic_director.policy import Policy, load_policy

STOP_EXIT = 10
MAX_FILE_BYTES = 64 << 20  # an untracked file larger than this counts as over the line limit
MIN_GIT = (2, 45)  # GIT_NO_LAZY_FETCH, which keeps a lazy fetch from running a transport command
REPLY_FAIL_BUDGET = 3  # failed replies to one prompt before the run stops
REJECT_CAP = 10  # rejects per session in one run, never reset by an approval
REJECT_BUDGET = 3  # consecutive rejects for one session, with no approval between, before the run stops


def stop(kind: str, detail: str) -> NoReturn:
    print(f"STOP {kind} {detail}", flush=True)
    sys.exit(STOP_EXIT)


def get(server: str, path: str, directory: str, attempts: int = 3) -> object | None:
    query = urllib.parse.urlencode({"directory": directory})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(f"{server}{path}?{query}", timeout=30) as r:  # noqa: S310 - the URL is the configured local herdr server; this adapter fails closed
                data: object = json.load(r)
                return data
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(5)
    return None


def reply_once(server: str, directory: str, pid: str, reply: str = "once", message: str = "") -> None:
    """Answer a prompt `once`, or `reject` it with a message the model reads as feedback."""
    query = urllib.parse.urlencode({"directory": directory})
    body = {"reply": reply, **({"message": message} if message else {})}
    req = urllib.request.Request(  # noqa: S310 - the URL is the configured local herdr server; this adapter fails closed
        f"{server}/permission/{pid}/reply?{query}",
        data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10):  # noqa: S310 - the URL is the configured local herdr server; this adapter fails closed
        pass


def opencode_request(prompt: dict[str, Any], label: str, directory: str, root: str | None = None) -> dict[str, Any]:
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


class NoBase(Exception):
    """A branch with no upstream and no origin/HEAD or origin/<default_branch> to compare against."""


def count_lines(path: Path, root: Path, budget: int) -> int:
    """Lines in a regular file inside `root`, read in chunks; a last line with no final newline counts.

    Reads at most the size the open descriptor reports. A file over MAX_FILE_BYTES counts as over
    `budget`, and counting stops once the count passes `budget`. A symlink, a non-regular file, or a
    file whose real path is outside `root` counts zero and is never read.
    """
    try:
        resolved = Path(os.path.realpath(path))
        if (resolved.parent != root and root not in resolved.parents) or resolved.is_symlink():
            return 0
        fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return 0
    with os.fdopen(fd, "rb") as f:
        try:
            st, named = os.fstat(fd), os.stat(resolved)
        except OSError:
            return 0
        if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (named.st_dev, named.st_ino):
            return 0
        if st.st_size > MAX_FILE_BYTES:
            return budget + 1
        total, last, left = 0, b"\n", st.st_size
        while total <= budget and left > 0 and (chunk := f.read(min(1 << 20, left))):
            left -= len(chunk)
            total += chunk.count(b"\n")
            last = chunk[-1:]
    return total + (last != b"\n")


# Applied to every runner git call: the principal controls the repository config, so nothing it
# sets may run a command or reach the network.
_GIT_OVERRIDES = {"core.fsmonitor": "false", "core.sshCommand": "", "core.gitProxy": "",
                  "credential.helper": ""}


def _git_env(directory: str) -> dict[str, str]:
    """The environment for one git call: lazy fetch off, no prompts, and every filter driver blanked.

    Overrides travel as GIT_CONFIG_KEY_n and GIT_CONFIG_VALUE_n, which never split a key at `=`.
    The driver list is read fresh for each call.
    """
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_CONFIG_COUNT": "0"}
    r = subprocess.run(["git", "-C", directory, "config", "-z", "--get-regexp", r"^filter\."],
                       capture_output=True, text=True, errors="surrogateescape", timeout=60, env=env,
                       check=False)
    overrides = dict(_GIT_OVERRIDES)
    for rec in filter(None, r.stdout.split("\0")):
        key = rec.split("\n", 1)[0]
        name = key[len("filter."):key.rindex(".")]
        overrides.update({f"filter.{name}.{var}": value for var, value in
                          (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false"))})
    env["GIT_CONFIG_COUNT"] = str(len(overrides))
    for i, (key, value) in enumerate(overrides.items()):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    return env


@overload
def _git(directory: str, *args: str, ok: tuple[int, ...]) -> str | None: ...
@overload
def _git(directory: str, *args: str) -> str: ...
def _git(directory: str, *args: str, ok: tuple[int, ...] = ()) -> str | None:
    """One read-only git call in `directory`: its stdout, None for an allowed exit code, an error for any other."""
    r = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True,
                       errors="surrogateescape", timeout=60,
                       env=_git_env(directory), check=False)
    if r.returncode in ok:
        return None
    if r.returncode:
        raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
    return r.stdout


def _excluded(name: str, exclude: list[str]) -> bool:
    """Whether a changed path matches one of the exclude globs."""
    return any(fnmatch.fnmatch(name, g) for g in exclude)


def _base_commit(directory: str, default_branch: str) -> str:
    """The commit to compare the worktree against: its upstream, else its merge base with origin/HEAD or origin/<default>."""
    base = _git(directory, "rev-parse", "--verify", "--quiet", "@{upstream}^{commit}", ok=(1,))
    if base is None:  # exit 1 means the ref is absent; any other failure is a real error
        for ref in ("origin/HEAD", f"origin/{default_branch}"):
            if _git(directory, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", ok=(1,)) is not None:
                return _git(directory, "merge-base", "HEAD", ref).strip()
        msg = f"no upstream, origin/HEAD or origin/{default_branch}"
        raise NoBase(msg)
    return base.strip()


def _tracked_lines(directory: str, base: str, exclude: list[str]) -> int:
    """Changed lines of tracked files against the base; a binary diff and an excluded path add nothing."""
    total = 0
    for line in _git(directory, "diff", "--numstat", "--no-ext-diff", "--no-textconv", base).splitlines():
        added, deleted, name = line.split("\t", 2)
        if added != "-" and not _excluded(name, exclude):
            total += int(added) + int(deleted)
    return total


def _untracked_lines(directory: str, root: Path, total: int, exclude: list[str], limit: int) -> int:
    """Lines of untracked files added to the running total; counting stops once the total passes the limit."""
    for name in _git(directory, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if total > limit:
            break
        path = root / name
        if name and not path.is_symlink() and not _excluded(name, exclude):
            total += count_lines(path, root, limit - total)
    return total


def unpublished_lines(directory: str, exclude: list[str], default_branch: str = "main",
                      limit: int = 700) -> int:
    """Changed lines in the worktree that are not on its pushed branch, untracked files included.

    Paths matching an `exclude` glob (generated files, for example) are not counted. Counting stops
    once the total passes `limit`, so a result above `limit` is a lower bound.

    The base is the branch's upstream, or its merge base with origin/HEAD, or with
    origin/<default_branch>, when it has none; with no base at all it raises NoBase. Read-only:
    never touches the index. Symlinks are skipped and never opened.
    """
    base = _base_commit(directory, default_branch)
    root = Path(directory).resolve()
    return _untracked_lines(directory, root, _tracked_lines(directory, base, exclude), exclude, limit)


def _str_list(cfg: dict[str, Any], key: str, default: list[str]) -> list[str]:
    """A setting that must be a list of strings."""
    value = cfg.get(key, default)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        msg = f"{key}: expected a list of strings"
        raise ValueError(msg)
    return value


@overload
def _name(table: dict[str, Any], key: str, default: None = None) -> str | None: ...
@overload
def _name(table: dict[str, Any], key: str, default: str) -> str: ...
def _name(table: dict[str, Any], key: str, default: str | None = None) -> str | None:
    """A setting that must be a non-empty string with no leading or trailing whitespace."""
    value = table.get(key, default)
    if value is not None and (not isinstance(value, str) or not value or value != value.strip()):
        msg = f"{key}: expected a non-empty string"
        raise ValueError(msg)
    return value


def require_git() -> None:
    """Refuse to run on a git too old to honour GIT_NO_LAZY_FETCH."""
    out = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=60,
                         check=False).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    if not m or (int(m[1]), int(m[2])) < MIN_GIT:
        msg = f"git {MIN_GIT[0]}.{MIN_GIT[1]} or later is required"
        raise ValueError(msg)


def _permission_list(prompts: list[Any]) -> bool:
    """Whether every entry of the list is a permission prompt with a string id."""
    return all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in prompts)


def _session_status(status: dict[Any, Any]) -> bool:
    """Whether every entry of the map is a session state with a string type."""
    return all(isinstance(v, dict) and isinstance(v.get("type"), str) for v in status.values())


def check_disk(disk_paths: list[str], min_free: float) -> None:
    """Stop when free space under a watched path fell below min_free_gb."""
    for path in disk_paths:
        free_gb = shutil.disk_usage(path).free / 2**30
        if free_gb < min_free:
            stop("disk", f"path={path} free={free_gb:.1f}G min={min_free}G")


def check_unpublished(targets: list[Any], exclude: list[str], default_branch: str, max_unpublished: int) -> None:
    """Stop when a target worktree holds too many unpublished changed lines, or when the check itself failed."""
    for t in targets:
        try:
            lines = unpublished_lines(t["directory"], exclude, default_branch, max_unpublished)
        except NoBase as e:
            stop("unpublished-no-base", f"label={t['label']} {e}")
        except Exception as e:  # noqa: BLE001 - any failed check is a stop, never a skip
            stop("unpublished-check-failed", f"label={t['label']} error={e!r}")
        if lines > max_unpublished:
            stop("unpublished", f"label={t['label']} lines={lines} max={max_unpublished}")


def forget_finished(reply_failures: dict[tuple[str, str], int], label: str, pending: set[tuple[str, str]]) -> None:
    """Drop the reply-failure counts whose prompt is gone: a count means something only while its prompt waits."""
    for key in [k for k in reply_failures if k[0] == label and k not in pending]:
        del reply_failures[key]


def record(jsonl: Path, req: dict[str, Any], pid: str, verdict: str, kind: str, detail: str) -> None:
    """Append the decision to the JSONL log; a log failure is reported on stderr and never changes the decision."""
    try:
        append_log(jsonl, {**log_entry({"request": req, "verdict": verdict, "kind": kind, "detail": detail}),
                           "id": pid})
    except Exception as e:  # noqa: BLE001 - a log failure never changes the decision
        print(f"agentic-director: log not written ({type(e).__name__})", file=sys.stderr)


def answer(server: str, policy: Policy, log: Path, jsonl: Path, approvals: dict[str, int],
           reply_failures: dict[tuple[str, str], int], rejects: dict[tuple[str, str], int],
           reject_total: dict[tuple[str, str], int], label: str, directory: str, p: dict[str, Any],
           rejected_now: set[tuple[str, str]]) -> None:
    """Reply to one prompt, or stop when its verdict says a human must act."""
    pats = p.get("patterns") or []
    skey = (label, str(p.get("sessionID") or ""))
    req = opencode_request(p, label, directory, policy.worktree_for(label))
    verdict, kind, why = decide(req, policy)
    if verdict not in (ONCE, REJECT):
        record(jsonl, req, p["id"], verdict, kind or "forbidden", why)
        note = " (already rejected by the session cascade)" if skey in rejected_now else ""
        stop(kind or "forbidden", f"label={label} id={p['id']} patterns={pats} matched={why}{note}")
    if skey in rejected_now:  # the session's reject already answered this prompt
        return
    try:
        if verdict == REJECT:
            reply_once(server, directory, p["id"], "reject", why)
        else:
            reply_once(server, directory, p["id"])
    except Exception as e:  # noqa: BLE001 - a still-pending prompt reappears next poll
        key = (label, p["id"])
        n = reply_failures[key] = reply_failures.get(key, 0) + 1
        print(f"reply-failed {label} {p['id']} {e}", flush=True)
        if n >= REPLY_FAIL_BUDGET:
            stop("reply-failed", f"label={label} id={p['id']} failures={n} error={e}")
        return
    reply_failures.pop((label, p["id"]), None)
    record(jsonl, req, p["id"], verdict, kind, why)
    if verdict == REJECT:
        rejected_now.add(skey)
        n = rejects[skey] = rejects.get(skey, 0) + 1
        total = reject_total[skey] = reject_total.get(skey, 0) + 1
        print(f"rejected {label} {p['id']} {why}", flush=True)
        if n >= REJECT_BUDGET or total > REJECT_CAP:
            stop(kind, f"label={label} session={skey[1]} rejects={total} matched={why}")
        return
    rejects.pop(skey, None)
    approvals[label] += 1
    first = (pats or [""])[0]
    with log.open("a") as f:
        f.write(f"{time.strftime('%F %T')} {label} once {p['id']} {first}\n")
    print(f"approved {label} {p['id']} {first}", flush=True)


def idle_check(sessions: dict[str, str | None], idle_since: dict[str, float], idle_stop: float,
               label: str, status: dict[Any, Any]) -> None:
    """Stop when the server shows the watched session idle past idle_stop_seconds."""
    # Only the server's status is evidence; a TUI spinner can outlive a dead session.
    session = sessions[label]
    if session is None:
        is_idle = status == {}
    else:  # another session in the same worktree can be busy while the principal is idle
        is_idle = session not in status or status[session]["type"] == "idle"
    if is_idle:
        since = idle_since.setdefault(label, time.time())
        if idle_stop and time.time() - since >= idle_stop:
            stop("idle", f"label={label} idle_for={int(time.time() - since)}s")
    else:
        idle_since.pop(label, None)


def ask_server(server: str, policy: Policy, log: Path, jsonl: Path, sessions: dict[str, str | None], approvals: dict[str, int],
               reply_failures: dict[tuple[str, str], int], rejects: dict[tuple[str, str], int],
               reject_total: dict[tuple[str, str], int], idle_since: dict[str, float], idle_stop: float,
               target: dict[str, Any]) -> None:
    """One server round for one target: questions, permission prompts, then the idle clock."""
    label, directory = target["label"], target["directory"]
    try:
        questions = get(server, "/question", directory)
        prompts = get(server, "/permission", directory)
        status = get(server, "/session/status", directory)
    except Exception as e:  # noqa: BLE001 - any failure means the server is not usable
        stop("server-unreachable", f"label={label} error={e}")
    if not isinstance(prompts, list) or not _permission_list(prompts):
        stop("server-unreachable", f"label={label} error=malformed permission list")
    if not isinstance(status, dict) or not _session_status(status):
        stop("server-unreachable", f"label={label} error=malformed session status")

    if questions:
        stop("question", f"label={label} {json.dumps(questions)[:1500]}")

    # A count only means something while its prompt stays pending.
    pending = {(label, p["id"]) for p in prompts}
    forget_finished(reply_failures, label, pending)
    rejected_now: set[tuple[str, str]] = set()  # sessions OpenCode already cascaded a reject to
    for p in prompts:
        answer(server, policy, log, jsonl, approvals, reply_failures, rejects, reject_total, label, directory, p,
               rejected_now)
    idle_check(sessions, idle_since, idle_stop, label, status)


def report_reply_failures(reply_failures: dict[tuple[str, str], int]) -> None:
    """Stop when a prompt whose replies kept failing is still pending at the end of the slice."""
    if reply_failures:
        stop("reply-failed", f"pending={sorted(reply_failures)} failures={reply_failures}")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        sys.exit(__doc__)
    try:
        cfg = tomllib.loads(Path(argv[0]).read_text())
        policy = load_policy(argv[0])
        targets = cfg["target"]
        # Claude Code and Codex targets are watched by liveness/herdr.py; polling them here reports a false idle.
        polled = [t for t in targets if harness_of(t) == "opencode"]
        slice_s = int(argv[argv.index("--slice") + 1]) if "--slice" in argv else 480
        server = _name(cfg, "server", "http://localhost:4096").rstrip("/")
        poll = non_negative(cfg, "poll_seconds", 15, float)
        idle_stop = non_negative(cfg, "idle_stop_seconds", 180, float)
        min_free = non_negative(cfg, "min_free_gb", 5, float)
        disk_paths = _str_list(cfg, "disk_paths", [str(Path.home())])
        require_idle_within_slice(idle_stop, slice_s)
        max_unpublished = non_negative(cfg, "max_unpublished_lines", 700, int)
        if max_unpublished:
            require_git()  # only the unpublished check runs git
        unpublished_every = non_negative(cfg, "unpublished_check_seconds", 300, float)
        unpublished_exclude = _str_list(cfg, "unpublished_exclude", [])
        default_branch = _name(cfg, "default_branch", "main")
        sessions = {t["label"]: _name(t, "session", None) for t in targets}
        approvals = {t["label"]: 0 for t in polled}
        log = Path(_name(cfg, "log", str(Path.home() / ".local/state/agent-watchdog/approvals.log"))).expanduser()
        log.parent.mkdir(parents=True, exist_ok=True)
        jsonl = Path(_name(cfg, "log_jsonl", str(Path.home() / ".local/state/agent-watchdog/opencode.jsonl"))).expanduser()
    except Exception as e:  # noqa: BLE001 - process boundary: a bad policy or setting is a stop
        stop("policy", f"error={e!r}")
    next_unpublished = 0.0
    reply_failures: dict[tuple[str, str], int] = {}
    rejects: dict[tuple[str, str], int] = {}  # (label, session) -> consecutive rejects
    reject_total: dict[tuple[str, str], int] = {}  # (label, session) -> rejects this run
    idle_since: dict[str, float] = {}
    deadline = time.time() + slice_s

    while time.time() < deadline:
        check_disk(disk_paths, min_free)
        if max_unpublished and time.time() >= next_unpublished:
            next_unpublished = time.time() + unpublished_every
            check_unpublished(targets, unpublished_exclude, default_branch, max_unpublished)
        for t in polled:
            ask_server(server, policy, log, jsonl, sessions, approvals, reply_failures, rejects, reject_total,
                       idle_since, idle_stop, t)
        time.sleep(poll)

    report_reply_failures(reply_failures)
    print(f"SLICE END approvals={approvals}", flush=True)


if __name__ == "__main__":
    main()
