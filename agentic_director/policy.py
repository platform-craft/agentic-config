"""Layered watchdog policy: the engine's built-in forbidden list, then project rules, then user grants.

The engine always applies its own BASE_FORBIDDEN; `Policy.forbidden` holds only the project's
additions, so nothing here can remove a built-in pattern. A grant is
standing permission that the user gave in words: it records those words, it names one directory
glob and one command prefix, and it ends on a date or when the task closes. A director never
writes a grant the user did not approve.
"""

import datetime as dt
import fnmatch
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODES = ("denylist", "allowlist")
TASK_CLOSE = "task-close"


class PolicyError(ValueError):
    """A policy or grants file that the loader refuses to use."""


@dataclass(frozen=True)
class Grant:
    id: str
    user_words: str
    directory: str
    argv: tuple[str, ...]
    expires: dt.date | None
    until: str | None

    def covers(self, directory: str, argv: list[str]) -> bool:
        return fnmatch.fnmatch(directory, self.directory) and tuple(argv[: len(self.argv)]) == self.argv


@dataclass(frozen=True)
class Policy:
    """The duck-typed policy `engine.decide` reads: mode, forbidden, deny, allow, allowed_dirs,
    grant_for. `forbidden` and `deny` are regexes on one simple command; `allow` holds argv
    prefixes."""

    mode: str
    forbidden: tuple[str, ...]
    allow: tuple[tuple[str, ...], ...]
    deny: tuple[str, ...]
    allowed_dirs: tuple[str, ...]
    worktrees: dict[str, str]
    grants: tuple[Grant, ...]
    dropped: tuple[str, ...]

    def grant_for(self, directory: str, argv: list[str]) -> Grant | None:
        return next((g for g in self.grants if g.covers(directory, argv)), None)

    def worktree_for(self, label: str) -> str | None:
        """The root a target's cwd and workdir must stay inside (the raw-text checks use it)."""
        return self.worktrees.get(label)


def _argv(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(t, str) and t for t in value):
        msg = f"{where}: expected a non-empty list of command tokens"
        raise PolicyError(msg)
    return tuple(value)


def _text(value: object, message: str, blank: bool = False) -> str:
    """A value that must be a string with content; `blank` also rejects a string of only whitespace."""
    if not isinstance(value, str) or not (value.strip() if blank else value):
        raise PolicyError(message)
    return value


def _expiry(raw: dict[str, Any], gid: str) -> dt.date | None:
    """The grant's expiry date: a `date`, a YYYY-MM-DD string, or None for a grant that runs until the task closes."""
    expires = raw.get("expires")
    if isinstance(expires, str):
        try:
            return dt.date.fromisoformat(expires)
        except ValueError as e:
            msg = f"grant {gid}: expires is not YYYY-MM-DD"
            raise PolicyError(msg) from e
    if expires is not None and not isinstance(expires, dt.date):
        msg = f"grant {gid}: expires is not a date"
        raise PolicyError(msg)
    return expires


def _grant(raw: dict[str, Any], today: dt.date) -> Grant | None:
    """One validated [grant] table; None when its expiry date has passed."""
    gid = raw.get("id")
    if not isinstance(gid, str) or not gid:
        msg = "grant without an id"
        raise PolicyError(msg)
    if raw.get("approved_by") != "user":
        msg = f'grant {gid}: approved_by must be "user"; only the user creates grants'
        raise PolicyError(msg)
    words = _text(raw.get("user_words"), f"grant {gid}: user_words must quote what the user said", True)
    directory = _text(raw.get("directory"), f"grant {gid}: directory glob required")
    expires, until = raw.get("expires"), raw.get("until")
    if (expires is None) == (until is None):
        msg = f'grant {gid}: set exactly one of expires (a date) or until = "{TASK_CLOSE}"'
        raise PolicyError(msg)
    if until is not None and until != TASK_CLOSE:
        msg = f'grant {gid}: until must be "{TASK_CLOSE}"'
        raise PolicyError(msg)
    expires = _expiry(raw, gid)
    if expires is not None and expires < today:
        return None
    return Grant(gid, words, directory, _argv(raw.get("argv"), f"grant {gid}"), expires, until)


def _regexes(cfg: dict[str, Any], key: str) -> tuple[str, ...]:
    pats = cfg.get(key, [])
    if not isinstance(pats, list):
        msg = f"{key}: expected a list of regexes"
        raise PolicyError(msg)
    for pat in pats:
        try:
            re.compile(pat)
        except (re.error, TypeError) as e:
            msg = f"{key}: bad pattern {pat!r}"
            raise PolicyError(msg) from e
    return tuple(pats)


def _allowed_dirs(cfg: dict[str, Any]) -> tuple[str, ...]:
    """The `allowed_dirs` setting: a list of absolute paths."""
    value = cfg.get("allowed_dirs", [])
    if not isinstance(value, list) or not all(isinstance(d, str) and d.startswith("/") for d in value):
        msg = "allowed_dirs: expected a list of absolute paths"
        raise PolicyError(msg)
    return tuple(value)


def _worktrees(cfg: dict[str, Any]) -> dict[str, str]:
    """Every target's worktree root: its `worktree` when it sets one, else its `directory`; both must be absolute."""
    worktrees: dict[str, str] = {}
    for t in cfg.get("target", []):
        if not isinstance(t.get("label"), str) or not isinstance(t.get("directory"), str):
            msg = "target: label and directory required"
            raise PolicyError(msg)
        worktrees[t["label"]] = t.get("worktree", t["directory"])
        for key in ("directory", "worktree"):
            if key in t and not (isinstance(t[key], str) and t[key].startswith("/")):
                msg = f"target {t['label']}: {key} must be an absolute path"
                raise PolicyError(msg)
    return worktrees


def _load_grants(grants_toml: str | Path | None, today: dt.date) -> tuple[tuple[Grant, ...], tuple[str, ...]]:
    """The live grants of the grants file, and the ids of the expired ones it holds."""
    grants: list[Grant] = []
    dropped: list[str] = []
    if grants_toml is None:
        return (), ()
    seen: set[str] = set()
    for raw in tomllib.loads(Path(grants_toml).read_text()).get("grant", []):
        g = _grant(raw, today)
        gid = raw["id"]
        if gid in seen:
            msg = f"grant {gid}: duplicate id"
            raise PolicyError(msg)
        seen.add(gid)
        if g is None:
            dropped.append(gid)
        else:
            grants.append(g)
    return tuple(grants), tuple(dropped)


def load_policy(project_toml: str | Path, grants_toml: str | Path | None = None,
                today: dt.date | None = None) -> Policy:
    today = today or dt.date.today()
    cfg = tomllib.loads(Path(project_toml).read_text())
    if "grant" in cfg:
        msg = "grants belong in the grants file, not the project file"
        raise PolicyError(msg)
    mode = cfg.get("mode", "denylist")
    if mode not in MODES:
        msg = f"mode must be one of {MODES}"
        raise PolicyError(msg)
    extra = _regexes(cfg, "extra_forbidden")
    deny = _regexes(cfg, "deny")
    allow = tuple(_argv(a, "allow") for a in cfg.get("allow", []))
    allowed_dirs = _allowed_dirs(cfg)
    worktrees = _worktrees(cfg)
    grants, dropped = _load_grants(grants_toml, today)

    return Policy(
        mode=mode,
        forbidden=extra,
        allow=allow,
        deny=deny,
        allowed_dirs=allowed_dirs,
        worktrees=worktrees,
        grants=grants,
        dropped=dropped,
    )
