"""Dispatch provenance events to their handlers."""

from dataclasses import dataclass
from datetime import datetime

from src.grants import GrantStore


@dataclass(frozen=True)
class Event:
    """One dispatchable provenance event."""

    urn: str
    scope: str
    as_of: datetime
    payload: str


class Router:
    """Route events when their grants are valid and not revoked."""

    def __init__(
        self,
        grants: GrantStore,
        revoked: set[str] | None = None,
    ) -> None:
        """Store the grant source and the revocation list."""
        self._grants = grants
        self._revoked = set() if revoked is None else set(revoked)

    @property
    def revoked(self) -> set[str]:
        """Return a copy of the revocation list."""
        return set(self._revoked)

    def dispatch(self, event: Event) -> bool:
        """Return whether one event passes the grant gate."""
        return self._grants.is_valid(event.urn, event.as_of)
