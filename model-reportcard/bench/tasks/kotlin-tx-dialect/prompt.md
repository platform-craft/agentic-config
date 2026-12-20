# Kotlin data layer task

Dimension: agentic-flow

## Candidate

You are given a small pure-Kotlin data layer with four concerns: typed results, SQL dialect rendering, thread-local transactions, and schema reference resolution. The public smoke test passes, but three interacting defects remain.

1. Transaction nesting is not atomic. `TransactionManager.inTransaction` opens a separate transaction when one is already active on the thread. Writes made in an inner block are not visible to the outer block, and an inner `DbResult.Err` lets outer writes escape instead of rolling them back. A nested successful block must join the active transaction. An error in any inner block must undo every write made since that block started. Only the outermost successful block may commit.

2. SQL dialect state leaks between statements. `QueryBuilder.prepare(dialect)` records the dialect in a builder-wide variable, and `PreparedStatement.render()` reads that variable later. Interleaving a Postgres, a MariaDB, and a SQLite statement makes every statement render with the last dialect. Each prepared statement must capture its dialect at `prepare()` time. Reserved words `order`, `user`, and `group` must be quoted with that dialect's quote character, a double quote for Postgres and SQLite and a backtick for MariaDB. A quote character inside an identifier must be doubled.

3. Reference resolution rejects valid graphs. `SchemaResolver.resolve(root, maxDepth)` keeps one visited set for the whole walk, so a diamond reference graph is reported as a cycle. Cycle detection must track only the active recursion path, while a separate set can deduplicate the returned order. The depth guard is also off by one: `maxDepth` is the maximum number of schemas on an active path, root included. A path that reaches that limit is valid. One more schema must produce `DbResult.Err` with code `DEPTH`. A real cycle must produce `DbResult.Err` with code `CYCLE`.

Keep the public API, file layout, and declaration names. Change only workspace source files. Run `bash run_tests.sh` to check your work. Do not add packages or network access.

## Grading

- Nested successful transactions join the active transaction, and an inner error rolls back all writes made since that inner block started.
- Interleaved prepared statements keep their own dialect and quote reserved words and embedded quote characters correctly.
- Diamond reference graphs resolve, real cycles return `CYCLE`, and the depth limit is enforced without an off-by-one error.
- The public smoke test still compiles and passes, with no new files outside `src/` and `test/`.
