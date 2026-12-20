/** Coordinates writes across nested transactions on one thread. */
class TransactionManager {
    private val committedLog = mutableListOf<String>()
    private val pending: ThreadLocal<MutableList<String>?> = ThreadLocal()

    fun write(value: String) {
        val buffer = pending.get()
        if (buffer == null) {
            committedLog.add(value)
        } else {
            buffer.add(value)
        }
    }

    fun committed(): List<String> = committedLog.toList()

    fun pendingWrites(): List<String> = pending.get()?.toList() ?: emptyList()

    fun <T> inTransaction(block: () -> DbResult<T>): DbResult<T> {
        val outer = pending.get()
        val nested = mutableListOf<String>()
        pending.set(nested)
        val result = block()
        when (result) {
            is DbResult.Ok -> committedLog.addAll(nested)
            is DbResult.Err -> if (outer != null) committedLog.addAll(outer)
        }
        pending.set(outer)
        return result
    }
}
