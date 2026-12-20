"""Replay stored provenance events through the router."""

from dataclasses import dataclass
from datetime import datetime

from src.grants import GrantStore
from src.router import Event, Router


@dataclass(frozen=True)
class StoredEvent:
    """One stored event with its claimed issuer binding."""

    urn: str
    issuer_urn: str
    scope: str
    as_of: datetime
    payload: str
    offline: bool = False


def replay(
    events: list[StoredEvent],
    grants: GrantStore,
    router: Router,
) -> tuple[int, int]:
    """Return the accepted and rejected counts for one replay batch."""
    accepted = 0
    rejected = 0
    for stored in events:
        grant = grants.get(stored.urn)
        if not stored.offline and (
            grant is None or grant.bound_urn != stored.issuer_urn
        ):
            rejected += 1
            continue
        event = Event(
            urn=stored.urn,
            scope=stored.scope,
            as_of=stored.as_of,
            payload=stored.payload,
        )
        if router.dispatch(event):
            accepted += 1
        else:
            rejected += 1
    return accepted, rejected
