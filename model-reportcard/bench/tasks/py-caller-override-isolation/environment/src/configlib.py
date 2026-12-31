#!/usr/bin/env python3
"""Settings holder with a deliberately unimplemented caller override."""

from collections.abc import Iterator
from contextlib import contextmanager

DEFAULT_TIMEOUT = 30


class Settings:
    def __init__(self, timeout: int) -> None:
        self.timeout = int(timeout)


_default = Settings(DEFAULT_TIMEOUT)


def default_timeout() -> int:
    return _default.timeout


def current_timeout() -> int:
    msg = "caller-scoped timeout is not implemented"
    raise NotImplementedError(msg)


@contextmanager
def use_timeout(timeout: int) -> Iterator[None]:
    _ = timeout
    msg = "caller-scoped timeout is not implemented"
    raise NotImplementedError(msg)
    yield  # pragma: no cover
