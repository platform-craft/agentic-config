/** Typed outcome of one database step. */
sealed class DbResult<out T> {
    data class Ok<out T>(
        val value: T,
    ) : DbResult<T>()

    data class Err(
        val code: String,
        val message: String,
    ) : DbResult<Nothing>()
}
