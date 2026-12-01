"""Liveness sources. The harness values and the numeric settings both runners share live here."""

import math
from collections.abc import Callable
from typing import Any, TypeVar

HARNESSES = ("opencode", "claude", "codex")

T = TypeVar("T")


def harness_of(target: dict[str, Any]) -> str:
    """The target's harness; a missing key means OpenCode. Any other unknown value is an error."""
    value = target.get("harness", "opencode")
    if not isinstance(value, str) or value not in HARNESSES:
        msg = f"target {target.get('label')}: harness must be one of {HARNESSES}, got {value!r}"
        raise ValueError(msg)
    return value


def non_negative(cfg: dict[str, Any], key: str, default: object, kind: Callable[[float], T]) -> T:
    """A setting that must be a finite number of at least zero; a bool or a string is refused."""
    value = cfg.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        msg = f"{key}: expected a finite number of at least 0"
        raise ValueError(msg)
    return kind(value)


def require_idle_within_slice(idle_stop: float, slice_s: int) -> None:
    """Idle time is kept per process, so an idle stop that outlasts one slice could never fire."""
    if idle_stop >= slice_s:
        msg = f"idle_stop_seconds ({idle_stop:g}) must be below the slice length ({slice_s})"
        raise ValueError(msg)
