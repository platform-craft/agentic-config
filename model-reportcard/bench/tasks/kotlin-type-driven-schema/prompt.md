# Kotlin type-driven schema task

Dimension: agentic-flow

## Candidate

You are given a small pure-Kotlin schema layer with typed results, alias resolution, validation, and normalization. The public smoke test passes, but three interacting defects remain.

1. Short type names leak into the normalized record. `TypeResolver.canonical` currently returns the trimmed input, so a declared `str` or `int` comes back with the spelling the generator cannot use. The layer knows three short names: `str`, `int`, and `bool`. Each must resolve to its Kotlin spelling. A name that is not one of those three must still pass through trimmed and unchanged, and casing must be preserved.

2. Validation overlooks repeated fields. `TypeResolver.validate` rejects a blank schema name and blank field names, but two fields with the same name in one schema are currently accepted. A repeated field name must produce `SchemaResult.Err` with code `DUPLICATE`. A blank schema name must keep its `NAME` code, a blank field name must keep its `FIELD` code, and a clean schema must still validate to `SchemaResult.Ok`.

3. Normalization ignores stable field order. `TypeResolver.normalize` validates and rewrites each type name but keeps the declared field order, so two schemas with the same fields in a different order normalize to different records. Normalized fields must be ordered alphabetically by field name. Nullability and default values must survive normalization unchanged, and an invalid schema must return its validation error without producing a record.

Keep the public API, file layout, and declaration names. Change only workspace source files. Run `bash run_tests.sh` to check your work. Do not add packages or network access.

## Grading

- The three short type names resolve to Kotlin spellings while other names pass through trimmed.
- Repeated field names produce `DUPLICATE`, and existing `NAME` and `FIELD` errors still work.
- Normalized fields are alphabetically ordered by name with nullability and defaults intact.
- A valid schema still normalizes to `SchemaResult.Ok` and an invalid schema returns its error unchanged.
