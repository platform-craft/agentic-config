# ADR-004: Provenance event handling

Status: Accepted

## Context

Provenance events arrive from live dispatch and from offline replay. Each event names a grant and an issuer. Grants can expire and can be revoked. Latency samples are collected from the same process that routes events.

## Decision

1. Grant binding. Every event must name the same URN as the bound URN of its grant. The replay path must verify this binding for every event, including events replayed from offline storage. A mismatch is rejected before dispatch.

2. Expiry time. Grant expiry is evaluated at the event's `as_of` timestamp. An implementation must not use wall-clock time for this check. Replaying an older event must reproduce its original decision.

3. Revocation. The router must consult the revocation list before it dispatches an event. A revoked grant is never dispatched, even when the grant has not expired.

4. Latency clock. Latency sampling must use `time.monotonic()`. Wall-clock adjustments must not change a duration sample. This rule is independent of the `as_of` rule for grant expiry.

## Consequences

Replay is deterministic. Revocation takes effect immediately. Latency samples stay comparable across clock adjustments.
