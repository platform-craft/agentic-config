/** Selects a local peer for each call and applies hosted fallback. */
class Router(
    peers: List<Peer>,
    private val allowHostedFallback: Boolean,
) {
    private val pool = PeerPool(peers)

    fun pool(): PeerPool = pool

    fun <T> route(call: () -> T): RouteResult<T> {
        val chosen =
            pool.claim { candidate ->
                candidate
                    .ids()
                    .filter { candidate.healthy(it) && candidate.maxSlots(it) > 0 }
                    .maxByOrNull { candidate.maxSlots(it) }
            }
        if (chosen == null) {
            if (allowHostedFallback) {
                return RouteResult.Routed("hosted", call())
            }
            throw IllegalStateException("all local peers are unavailable")
        }
        return RouteResult.Routed(chosen, pool.dispatch(chosen, call))
    }
}
