"""Grant storage and expiry evaluation."""

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class Grant:
    """One provenance grant with its binding and optional expiry."""

    urn: str
    bound_urn: str
    scope: str
    expires_at: datetime | None = None


class GrantStore:
    """Hold grants and answer validity questions."""

    def __init__(self) -> None:
        """Create an empty store."""
        self._grants: dict[str, Grant] = {}

    def add(self, grant: Grant) -> None:
        """Store one grant under its URN."""
        self._grants[grant.urn] = grant

    def get(self, urn: str) -> Grant | None:
        """Return the grant stored under one URN, if any."""
        return self._grants.get(urn)

    def is_valid(self, urn: str, as_of: datetime | None = None) -> bool:
        """Return whether one grant is unexpired at a decision time."""
        grant = self.get(urn)
        if grant is None:
            return False
        moment = as_of if as_of is not None else datetime.now(UTC)
        if grant.expires_at is None:
            return True
        return moment < grant.expires_at
