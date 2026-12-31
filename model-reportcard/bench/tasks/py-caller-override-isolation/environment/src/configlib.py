"""Settings holder with a deliberately unimplemented caller override."""
from contextlib import contextmanager
DEFAULT_TIMEOUT = 30
class Settings:
    def __init__(self, timeout: int) -> None: self.timeout = int(timeout)
_default = Settings(DEFAULT_TIMEOUT)
def default_timeout() -> int: return _default.timeout
def current_timeout() -> int:
    raise NotImplementedError("caller-scoped timeout is not implemented")
@contextmanager
def use_timeout(timeout: int):
    raise NotImplementedError("caller-scoped timeout is not implemented")
    yield  # pragma: no cover
