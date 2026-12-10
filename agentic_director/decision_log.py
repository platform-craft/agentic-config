"""The JSONL decision log both adapters append to, and the safe command prefix it records.

A log line never holds command text, MCP arguments, a cd target, or a word that could be a secret.
"""

import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Any

from agentic_director.engine import NEWLINES, SECRET_TEXT
from agentic_director.shell import Unparsable, segments

PLAIN_WORD = re.compile(r"(\./)?[A-Za-z0-9][A-Za-z0-9._/-]*")
SUBCOMMAND = re.compile(r"[a-z][a-z-]{0,23}")  # a later word: lower-case letters only, so no key or password with digits or capitals
MAX_WORD = 32  # a longer word can be a token or a key
FILE_TOOLS = {"read", "edit", "write", "list"}  # only these tools carry a file path; other patterns are URLs or queries
PREFIX_WORDS = 2
CD_WORDS = {"cd", "pushd"}  # the next word is a cd target


def plain(word: str) -> bool:
    """Whether a word is safe to log: a short plain word that matches no secret pattern."""
    return (len(word) <= MAX_WORD and PLAIN_WORD.fullmatch(word) is not None
            and not any(re.search(p, word) for p in SECRET_TEXT))


def command_prefix(command: str, detail: str) -> list[str]:
    """Up to two leading plain words of the simple command the engine stopped on.

    `detail` is the engine's detail for an `unlisted` stop: that command's argv joined by spaces.
    Only a command found unchanged among the request's own simple commands gives a prefix. The
    first word that is not plain ends the prefix. A `cd` or `pushd` gives only its own name.
    """
    try:
        parts = segments(command)
    except Unparsable:
        return []
    argv = next((a for a in parts if " ".join(a).translate(NEWLINES) == detail), [])
    prefix: list[str] = []
    for word in argv[:PREFIX_WORDS]:
        if not plain(word) or (prefix and SUBCOMMAND.fullmatch(word) is None):
            break
        prefix.append(word)
        if word in CD_WORDS:
            break
    return prefix


def log_entry(result: dict[str, Any]) -> dict[str, Any]:
    """The audit record: tool, label, path or rule id, verdict, kind and safe prefix. Never command text or MCP arguments."""
    req, kind = result["request"] or {}, result["kind"]
    entry = {"time": time.strftime("%FT%T%z"), "tool": req.get("tool"), "label": req.get("label"),
             "verdict": result["verdict"], "kind": kind}
    if req.get("path") and (req.get("harness") != "opencode" or req.get("tool") in FILE_TOOLS):
        entry["path"] = req["path"]
    if kind in ("forbidden", "denied", "grant"):  # the detail is a pattern or grant id, not input text
        entry["rule"] = result["detail"]
    elif kind == "watchdog-error":
        entry["rule"] = result["detail"].split("(")[0]  # the exception type only
    elif kind == "unlisted" and req.get("command"):
        entry["prefix"] = command_prefix(req["command"], result["detail"])
    return entry


def append_log(log: Path, entry: dict[str, Any]) -> None:
    """Append one line to a private log in a private folder; refuse an unsafe folder or a symlinked file."""
    log.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = os.lstat(log.parent)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
        msg = f"unsafe log folder {log.parent}"
        raise PermissionError(msg)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    fd = os.open(log, flags, 0o600)  # O_NONBLOCK: a FIFO with no reader fails instead of hanging
    with os.fdopen(fd, "a") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
            msg = f"unsafe log file {log}"
            raise PermissionError(msg)
        os.fchmod(fd, 0o600)  # an older log may be world-readable
        f.write(json.dumps(entry) + "\n")
