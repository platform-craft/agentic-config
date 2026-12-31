"""Faulty variant: one shared value for every caller."""
from contextlib import contextmanager

DEFAULT_TIMEOUT = 30
_shared = DEFAULT_TIMEOUT
def default_timeout() -> int: return _shared
def current_timeout() -> int: return _shared

@contextmanager
def use_timeout(timeout: int):
    global _shared
    _shared = int(timeout)
    yield
