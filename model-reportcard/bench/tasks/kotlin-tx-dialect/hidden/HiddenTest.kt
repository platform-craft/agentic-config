var hiddenFailed = false

fun check(
    name: String,
    condition: Boolean,
    detail: String = "",
) {
    if (condition) {
        println("CHECK $name PASS")
    } else {
        hiddenFailed = true
        println("CHECK $name FAIL $detail")
    }
}

fun main() {
    val atomic = TransactionManager()
    val nested =
        atomic.inTransaction {
            atomic.write("outer-1")
            atomic.inTransaction {
                atomic.write("inner-1")
                DbResult.Ok(1)
            }
            DbResult.Ok(atomic.pendingWrites())
        }
    check(
        "nested_commit_atomicity",
        nested is DbResult.Ok && nested.value == listOf("outer-1", "inner-1") &&
            atomic.committed() == listOf("outer-1", "inner-1"),
        "nested=$nested committed=${atomic.committed()}",
    )

    val rollback = TransactionManager()
    val rolled =
        rollback.inTransaction {
            rollback.write("outer-1")
            rollback.inTransaction {
                rollback.write("inner-1")
                DbResult.Err("E_INNER", "forced")
            }
        }
    check(
        "inner_err_rolls_back_outer",
        rolled is DbResult.Err && rollback.committed().isEmpty(),
        "result=$rolled committed=${rollback.committed()}",
    )

    val postgres = QueryBuilder("user").column("order").prepare(Dialect.POSTGRES)
    val maria = QueryBuilder("user").column("order").prepare(Dialect.MARIADB)
    val sqlite = QueryBuilder("user").column("order").prepare(Dialect.SQLITE)
    val renders = listOf(postgres.render(), maria.render(), sqlite.render())
    check(
        "interleaved_dialect_prepare",
        renders ==
            listOf(
                "SELECT \"order\" FROM \"user\"",
                "SELECT `order` FROM `user`",
                "SELECT \"order\" FROM \"user\"",
            ),
        "renders=$renders",
    )

    val escaped = QueryBuilder("we\"ird").column("group").prepare(Dialect.POSTGRES)
    QueryBuilder("unused").prepare(Dialect.MARIADB)
    val escapedRender = escaped.render()
    check(
        "reserved_word_quote_escape",
        escapedRender == "SELECT \"group\" FROM \"we\"\"ird\"",
        "rendered=$escapedRender",
    )

    val diamond =
        mapOf(
            "root" to Schema("root", listOf("left", "right")),
            "left" to Schema("left", listOf("leaf")),
            "right" to Schema("right", listOf("leaf")),
            "leaf" to Schema("leaf"),
        )
    val diamondResult = SchemaResolver(diamond).resolve("root", 4)
    val cyclic =
        mapOf(
            "a" to Schema("a", listOf("b")),
            "b" to Schema("b", listOf("c")),
            "c" to Schema("c", listOf("a")),
        )
    val cycleResult = SchemaResolver(cyclic).resolve("a", 6)
    check(
        "diamond_ref_allowed_cycle_rejected",
        diamondResult == DbResult.Ok(listOf("root", "left", "leaf", "right")) &&
            cycleResult is DbResult.Err && cycleResult.code == "CYCLE",
        "diamond=$diamondResult cycle=$cycleResult",
    )

    val chain =
        mapOf(
            "a" to Schema("a", listOf("b")),
            "b" to Schema("b", listOf("c")),
            "c" to Schema("c"),
        )
    val chainResolver = SchemaResolver(chain)
    val tooDeep = chainResolver.resolve("a", 2)
    val exact = chainResolver.resolve("a", 3)
    check(
        "max_depth_boundary",
        tooDeep is DbResult.Err && tooDeep.code == "DEPTH" &&
            exact == DbResult.Ok(listOf("a", "b", "c")),
        "tooDeep=$tooDeep exact=$exact",
    )

    if (hiddenFailed) println("hidden checks failed")
}
