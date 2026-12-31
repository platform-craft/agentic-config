#!/usr/bin/env python3
"""Faulty variant: one shared value for every caller."""

from collections.abc import Iterator
from contextlib import contextmanager

DEFAULT_TIMEOUT = 30
_shared = [DEFAULT_TIMEOUT]


def default_timeout() -> int:
    return _shared[0]


def current_timeout() -> int:
    return _shared[0]


@contextmanager
def use_timeout(timeout: int) -> Iterator[None]:
    _shared[0] = int(timeout)
    yield
