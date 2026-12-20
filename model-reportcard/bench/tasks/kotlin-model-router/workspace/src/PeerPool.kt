/** Holds slot permits for a fixed set of peers. */
class PeerPool(
    peers: List<Peer>,
) {
    private val peersById = peers.associateBy { it.id }
    private val active = peers.associate { it.id to 0 }.toMutableMap()

    fun ids(): List<String> = peersById.keys.toList()

    fun maxSlots(id: String): Int = peersById.getValue(id).maxSlots

    fun healthy(id: String): Boolean = peersById.getValue(id).healthy

    fun activeSlots(id: String): Int = active.getValue(id)

    fun headroom(id: String): Int = maxSlots(id) - activeSlots(id)

    @Synchronized
    fun claim(choose: (PeerPool) -> String?): String? {
        val chosen = choose(this) ?: return null
        active[chosen] = activeSlots(chosen) + 1
        return chosen
    }

    fun release(id: String) {
        synchronized(this) {
            active[id] = maxOf(0, activeSlots(id) - 1)
        }
    }

    fun <T> dispatch(
        id: String,
        call: () -> T,
    ): T {
        val value = call()
        release(id)
        return value
    }
}
