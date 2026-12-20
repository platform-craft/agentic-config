/** One backend peer and its slot capacity. */
data class Peer(
    val id: String,
    val maxSlots: Int,
    val healthy: Boolean = true,
)

/** Typed outcome of one routing attempt. */
sealed class RouteResult<out T> {
    data class Routed<out T>(
        val peerId: String,
        val value: T,
    ) : RouteResult<T>()

    data class Exhausted(
        val status: Int,
        val reason: String,
    ) : RouteResult<Nothing>()
}

/** Failure raised by a backend invocation inside a route. */
class BackendException(
    message: String,
) : RuntimeException(message)
