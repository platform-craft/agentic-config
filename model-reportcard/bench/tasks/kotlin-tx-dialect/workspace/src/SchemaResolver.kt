/** One schema node and the names it references. */
data class Schema(
    val name: String,
    val refs: List<String> = emptyList(),
)

/** Resolves schema references while guarding cycles and depth. */
class SchemaResolver(
    private val schemas: Map<String, Schema>,
) {
    fun resolve(
        root: String,
        maxDepth: Int,
    ): DbResult<List<String>> {
        val visited = mutableSetOf<String>()
        val order = mutableListOf<String>()

        fun walk(
            name: String,
            depth: Int,
        ): DbResult<Unit> {
            if (name in visited) {
                return DbResult.Err("CYCLE", "cycle at $name")
            }
            if (depth > maxDepth) {
                return DbResult.Err("DEPTH", "depth exceeded at $name")
            }
            val schema = schemas[name] ?: return DbResult.Err("MISSING", "unknown schema $name")
            visited.add(name)
            order.add(name)
            for (ref in schema.refs) {
                val outcome = walk(ref, depth + 1)
                if (outcome is DbResult.Err) return outcome
            }
            return DbResult.Ok(Unit)
        }

        val result = walk(root, 0)
        if (result is DbResult.Err) return result
        return DbResult.Ok(order.toList())
    }
}
