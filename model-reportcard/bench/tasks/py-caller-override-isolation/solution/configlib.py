#!/usr/bin/env python3
"""Reference: caller-scoped timeout backed by a ContextVar."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

DEFAULT_TIMEOUT = 30


class Settings:
    def __init__(self, timeout: int) -> None:
        self.timeout = int(timeout)


_default = Settings(DEFAULT_TIMEOUT)
_override: ContextVar[int | None] = ContextVar("timeout_override", default=None)


def default_timeout() -> int:
    return _default.timeout


def current_timeout() -> int:
    value = _override.get()
    return _default.timeout if value is None else value


@contextmanager
def use_timeout(timeout: int) -> Iterator[None]:
    token = _override.set(int(timeout))
    try:
        yield
    finally:
        _override.reset(token)
