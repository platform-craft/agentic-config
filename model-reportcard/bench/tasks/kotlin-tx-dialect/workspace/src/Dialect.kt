/** SQL dialects supported by the query renderer. */
enum class Dialect(
    val quote: String,
) {
    POSTGRES("\""),
    MARIADB("`"),
    SQLITE("\""),
}

private val reservedWords = setOf("order", "user", "group")

/** Builds a select statement and prepares it for one database dialect. */
class QueryBuilder(
    private val table: String,
) {
    private val columns = mutableListOf<String>()

    companion object {
        internal var activeDialect: Dialect = Dialect.POSTGRES
    }

    fun column(name: String): QueryBuilder {
        columns.add(name)
        return this
    }

    fun prepare(dialect: Dialect): PreparedStatement {
        activeDialect = dialect
        return PreparedStatement(table, columns.toList())
    }
}

/** Renders a prepared select statement for a dialect. */
class PreparedStatement(
    private val table: String,
    private val columns: List<String>,
) {
    fun render(): String {
        val quote = QueryBuilder.activeDialect.quote
        val selected = columns.joinToString(", ") { quoteIdentifier(it, quote) }
        return "SELECT $selected FROM ${quoteIdentifier(table, quote)}"
    }

    private fun quoteIdentifier(
        name: String,
        quote: String,
    ): String {
        val needsQuotes =
            name.lowercase() in reservedWords ||
                name.contains(quote) ||
                name.contains(' ')
        return if (needsQuotes) {
            quote + name.replace(quote, quote + quote) + quote
        } else {
            name
        }
    }
}
