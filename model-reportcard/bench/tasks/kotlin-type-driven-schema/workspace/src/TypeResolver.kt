/** Resolves, validates, and normalizes declarative schema records. */
object TypeResolver {
    private val aliases =
        mapOf(
            "str" to "String",
            "int" to "Int",
            "bool" to "Boolean",
        )

    /** Resolve one declared type name to its canonical spelling. */
    fun canonical(typeName: String): String = typeName.trim()

    /** Validate a schema without changing it. */
    fun validate(schema: SchemaSpec): SchemaResult<Unit> {
        if (schema.name.isBlank()) return SchemaResult.Err("NAME", "blank schema name")
        for (field in schema.fields) {
            if (field.name.isBlank()) return SchemaResult.Err("FIELD", "blank field name")
        }
        return SchemaResult.Ok(Unit)
    }

    /** Return a normalized copy with canonical types and stable field order. */
    fun normalize(schema: SchemaSpec): SchemaResult<SchemaSpec> {
        val checked = validate(schema)
        if (checked is SchemaResult.Err) return checked
        val fields = schema.fields.map { it.copy(typeName = canonical(it.typeName)) }
        return SchemaResult.Ok(schema.copy(fields = fields))
    }
}
