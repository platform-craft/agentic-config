var publicFailed = false

fun smoke(
    name: String,
    condition: Boolean,
) {
    println("PUBLIC $name ${if (condition) "PASS" else "FAIL"}")
    if (!condition) publicFailed = true
}

fun main() {
    smoke("result_type", DbResult.Ok(7).value == 7)

    val manager = TransactionManager()
    val outcome =
        manager.inTransaction {
            manager.write("seed-write")
            DbResult.Ok(1)
        }
    smoke("simple_transaction", outcome is DbResult.Ok && manager.committed() == listOf("seed-write"))

    val rendered = QueryBuilder("orders").column("id").prepare(Dialect.POSTGRES).render()
    smoke("simple_prepare", rendered == "SELECT id FROM orders")

    val schemas =
        mapOf(
            "a" to Schema("a", listOf("b")),
            "b" to Schema("b"),
        )
    val resolved = SchemaResolver(schemas).resolve("a", 3)
    smoke("simple_resolve", resolved == DbResult.Ok(listOf("a", "b")))

    if (publicFailed) throw IllegalStateException("public smoke checks failed")
}
