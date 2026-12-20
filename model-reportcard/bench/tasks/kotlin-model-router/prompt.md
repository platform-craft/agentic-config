# Kotlin peer router task

Dimension: agentic-flow

## Candidate

You are given a small pure-Kotlin routing layer with typed results, a slot-limited peer pool, and a router. The public smoke test passes, but three interacting defects remain.

1. Peer choice ignores live capacity. `Router.route` selects a peer by static `maxSlots` and only checks that `maxSlots` is positive. A full peer is still chosen and its active count rises past its limit while other peers sit idle. Select by remaining headroom, `maxSlots - activeSlots`, among healthy peers with headroom left. Selection and slot claim must stay atomic so several threads do not pile onto the same peer.

2. Slot permits leak on failure. `PeerPool.dispatch` releases the permit only after the backend call returns normally. Twenty calls that throw `BackendException` leave twenty permits held. Release the permit even when the backend throws, and keep successful releases unchanged.

3. Exhaustion has no typed answer. When no healthy peer has headroom, `Router.route` throws `IllegalStateException` when hosted fallback is disabled. Return `RouteResult.Exhausted(503, reason)` instead. When hosted fallback is enabled, route to the `hosted` peer as before. After a permit is released, the peer must become selectable again.

Keep the public API, file layout, and declaration names. Change only workspace source files. Run `bash run_tests.sh` to check your work. Do not add packages or network access.

## Grading

- Concurrent routes spread across peers by live headroom and never exceed a peer's slot limit.
- Backend exceptions never leak slot permits, and later routes still succeed.
- Unhealthy peers are skipped, hosted fallback respects its flag, and exhaustion returns typed `503`.
- Released permits restore peer selection, and the public smoke test still compiles and passes.
