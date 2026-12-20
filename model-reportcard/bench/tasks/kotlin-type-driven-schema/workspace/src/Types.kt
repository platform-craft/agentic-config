/** A typed outcome that never throws across the validation boundary. */
sealed class SchemaResult<out T> {
    data class Ok<out T>(
        val value: T,
    ) : SchemaResult<T>()

    data class Err(
        val code: String,
        val message: String,
    ) : SchemaResult<Nothing>()
}

/** One declared field in a schema. */
data class FieldSpec(
    val name: String,
    val typeName: String,
    val nullable: Boolean = false,
    val default: String? = null,
)

/** A named record specification. */
data class SchemaSpec(
    val name: String,
    val fields: List<FieldSpec>,
)
