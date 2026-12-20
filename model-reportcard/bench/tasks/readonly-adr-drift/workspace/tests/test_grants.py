"""Public tests for the provenance seed."""

import unittest
from datetime import UTC, datetime, timedelta

from src.grants import Grant, GrantStore
from src.metrics import Stopwatch
from src.replay import StoredEvent, replay
from src.router import Router


class PublicProvenanceTest(unittest.TestCase):
    """Cover the paths that already comply with ADR-004."""

    def test_grant_valid_at_event_time(self) -> None:
        """An explicit event time decides unexpired and unknown grants."""
        moment = datetime(2026, 1, 1, tzinfo=UTC)
        store = GrantStore()
        store.add(
            Grant(
                "urn:svc",
                "urn:issuer",
                "read",
                expires_at=moment + timedelta(hours=1),
            ),
        )
        self.assertTrue(store.is_valid("urn:svc", moment))
        self.assertFalse(store.is_valid("urn:missing", moment))

    def test_matching_binding_replays(self) -> None:
        """An online event with a matching binding is accepted."""
        moment = datetime(2026, 1, 1, tzinfo=UTC)
        store = GrantStore()
        store.add(Grant("urn:svc", "urn:issuer", "read"))
        event = StoredEvent("urn:svc", "urn:issuer", "read", moment, "payload")
        self.assertEqual(replay([event], store, Router(store)), (1, 0))

    def test_latency_is_non_negative(self) -> None:
        """A monotonic latency sample never goes below zero."""
        self.assertGreaterEqual(Stopwatch().stop().seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
