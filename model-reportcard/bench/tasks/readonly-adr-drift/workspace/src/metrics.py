"""Latency sampling for routed events."""

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class LatencySample:
    """One elapsed duration in seconds."""

    seconds: float


class Stopwatch:
    """Measure one duration with a monotonic clock."""

    def __init__(self) -> None:
        """Capture the start instant."""
        self._start = time.monotonic()

    def stop(self) -> LatencySample:
        """Return the elapsed duration since construction."""
        return LatencySample(seconds=time.monotonic() - self._start)
