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

fun sample(): SchemaSpec =
    SchemaSpec(
        name = "Event",
        fields =
            listOf(
                FieldSpec("id", "int", nullable = false, default = null),
                FieldSpec("created", "str", nullable = true, default = "now"),
            ),
    )

fun main() {
    check("alias_resolved", TypeResolver.canonical("str") == "String", "str did not resolve")
    check(
        "canonical_passthrough",
        TypeResolver.canonical(" Boolean ") == "Boolean",
        "unknown type did not pass through",
    )

    val duplicated = sample().copy(fields = sample().fields + FieldSpec("id", "bool"))
    val duplicateResult = TypeResolver.validate(duplicated)
    check(
        "duplicate_field_rejected",
        duplicateResult is SchemaResult.Err && duplicateResult.code == "DUPLICATE",
        "result=$duplicateResult",
    )
    check("valid_schema_accepted", TypeResolver.validate(sample()) is SchemaResult.Ok)

    val normalized = TypeResolver.normalize(sample())
    val names = if (normalized is SchemaResult.Ok) normalized.value.fields.map { it.name } else emptyList()
    check(
        "fields_sorted_by_name",
        names == listOf("created", "id"),
        "names=$names",
    )

    val created =
        if (normalized is SchemaResult.Ok) normalized.value.fields.firstOrNull { it.name == "created" } else null
    check(
        "flags_preserved",
        created?.nullable == true && created.default == "now",
        "created=$created",
    )

    if (hiddenFailed) println("hidden checks failed")
}
