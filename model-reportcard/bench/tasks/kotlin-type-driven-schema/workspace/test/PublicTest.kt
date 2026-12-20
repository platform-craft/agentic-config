var publicFailed = false

fun smoke(
    name: String,
    condition: Boolean,
) {
    println("PUBLIC $name ${if (condition) "PASS" else "FAIL"}")
    if (!condition) publicFailed = true
}

fun main() {
    smoke("canonical_passthrough", TypeResolver.canonical("Int") == "Int")
    val valid = SchemaSpec("Event", listOf(FieldSpec("id", "int")))
    smoke("valid_accepted", TypeResolver.validate(valid) is SchemaResult.Ok)
    val normalized = TypeResolver.normalize(valid)
    smoke(
        "normalize_keeps_fields",
        normalized is SchemaResult.Ok && normalized.value.fields.size == 1,
    )

    if (publicFailed) throw IllegalStateException("public smoke checks failed")
}
