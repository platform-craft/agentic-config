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
    hung_minutes: int
    max_unpublished_lines: int
    unpublished_check_seconds: int
    unpublished_exclude: tuple[str, ...]

    def grant_for(self, directory: str, argv: list[str]) -> Grant | None:
        return next((g for g in self.grants if g.covers(directory, argv)), None)

    def allowed(self, argv: list[str]) -> bool:
        return _prefixed(argv, self.allow)

    def worktree_for(self, label: str) -> str | None:
        """The root a target's cwd and workdir must stay inside (the raw-text checks use it)."""
        return self.worktrees.get(label)


def _prefixed(argv: list[str], prefixes) -> bool:
    return any(tuple(argv[: len(prefix)]) == prefix for prefix in prefixes)


def _argv(value, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(t, str) and t for t in value):
        raise PolicyError(f"{where}: expected a non-empty list of command tokens")
    return tuple(value)


def _grant(raw: dict, today: dt.date) -> Grant | None:
    gid = raw.get("id")
    if not isinstance(gid, str) or not gid:
        raise PolicyError("grant without an id")
    if raw.get("approved_by") != "user":
        raise PolicyError(f"grant {gid}: approved_by must be \"user\"; only the user creates grants")
    words = raw.get("user_words")
    if not isinstance(words, str) or not words.strip():
        raise PolicyError(f"grant {gid}: user_words must quote what the user said")
    directory = raw.get("directory")
    if not isinstance(directory, str) or not directory:
        raise PolicyError(f"grant {gid}: directory glob required")
    expires, until = raw.get("expires"), raw.get("until")
    if (expires is None) == (until is None):
        raise PolicyError(f"grant {gid}: set exactly one of expires (a date) or until = \"{TASK_CLOSE}\"")
    if until is not None and until != TASK_CLOSE:
        raise PolicyError(f"grant {gid}: until must be \"{TASK_CLOSE}\"")
    if isinstance(expires, str):
        try:
            expires = dt.date.fromisoformat(expires)
        except ValueError as e:
            raise PolicyError(f"grant {gid}: expires is not YYYY-MM-DD") from e
    elif expires is not None and not isinstance(expires, dt.date):
        raise PolicyError(f"grant {gid}: expires is not a date")
    if expires is not None and expires < today:
        return None
    return Grant(gid, words, directory, _argv(raw.get("argv"), f"grant {gid}"), expires, until)


def _regexes(cfg: dict, key: str) -> tuple[str, ...]:
    pats = cfg.get(key, [])
    if not isinstance(pats, list):
        raise PolicyError(f"{key}: expected a list of regexes")
    for pat in pats:
        try:
            re.compile(pat)
        except (re.error, TypeError) as e:
            raise PolicyError(f"{key}: bad pattern {pat!r}") from e
    return tuple(pats)


def load_policy(project_toml: str | Path, grants_toml: str | Path | None = None,
                today: dt.date | None = None) -> Policy:
    today = today or dt.date.today()
    cfg = tomllib.loads(Path(project_toml).read_text())
    if "grant" in cfg:
        raise PolicyError("grants belong in the grants file, not the project file")
    mode = cfg.get("mode", "denylist")
    if mode not in MODES:
        raise PolicyError(f"mode must be one of {MODES}")
    extra = _regexes(cfg, "extra_forbidden")
    deny = _regexes(cfg, "deny")
    allow = tuple(_argv(a, "allow") for a in cfg.get("allow", []))
    allowed_dirs = cfg.get("allowed_dirs", [])
    if not isinstance(allowed_dirs, list) or not all(isinstance(d, str) and d.startswith("/") for d in allowed_dirs):
        raise PolicyError("allowed_dirs: expected a list of absolute paths")
    worktrees = {}
    for t in cfg.get("target", []):
        if not isinstance(t.get("label"), str) or not isinstance(t.get("directory"), str):
            raise PolicyError("target: label and directory required")
        worktrees[t["label"]] = t.get("worktree", t["directory"])

    grants: list[Grant] = []
    dropped: list[str] = []
    if grants_toml is not None:
        seen: set[str] = set()
        for raw in tomllib.loads(Path(grants_toml).read_text()).get("grant", []):
            g = _grant(raw, today)
            gid = raw["id"]
            if gid in seen:
                raise PolicyError(f"grant {gid}: duplicate id")
            seen.add(gid)
            if g is None:
                dropped.append(gid)
            else:
                grants.append(g)

    return Policy(
        mode=mode,
        forbidden=extra,
        allow=allow,
        deny=deny,
        allowed_dirs=tuple(allowed_dirs),
        worktrees=worktrees,
        grants=tuple(grants),
        dropped=tuple(dropped),
        hung_minutes=int(cfg.get("hung_minutes", 25)),
        max_unpublished_lines=int(cfg.get("max_unpublished_lines", 700)),
        unpublished_check_seconds=int(cfg.get("unpublished_check_seconds", 300)),
        unpublished_exclude=tuple(cfg.get("unpublished_exclude", [])),
    )
