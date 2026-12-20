# Rust reconciler task

Dimension: agentic-flow

## Candidate

You are given a small standard-library-only Rust crate that reconciles a desired manifest against observed state. The public tests pass, but three interacting defects remain.

1. Teardown order is unsafe. `planner::plan` sorts creates in dependency order but sorts deletes in the same forward order. A delete plan must tear down dependents before their dependencies, using the reverse of the dependency order. Create order and cycle detection are already correct and must stay correct. A dependency cycle must still return an error.

2. Failed steps corrupt state. `apply::apply` writes a failed `Create` into the returned observed state and then applies its dependents. A failed step must leave no state behind, and every transitive dependent must get `StepOutcome::Blocked { dependency }` that names the original failing resource. Applied and deleted steps must stay unchanged.

3. Reconciliation is not idempotent. `manifest::diff` compares resources field for field. Host read-back sorts `tags` and `ports`, lowercases `kind`, and writes the default `replicas` value. Compare normalized resources instead, so a second reconcile of an unchanged manifest emits zero actions. A real change to a resource must still emit exactly one `Action::Update` and must not disturb its dependents.

Keep the public API, file layout, and type names. Change only workspace source files. Run `cargo test --offline` to check your work. Do not add dependencies or network access.

## Grading

- Deletes follow reverse dependency order while creates keep forward order and cycles are rejected.
- A failed create produces no phantom state and blocks every transitive dependent with a typed reason.
- A second reconcile of an unchanged manifest emits zero actions after unordered fields and defaults are normalized.
- One real update emits a single `Action::Update` and leaves unaffected dependents in observed state.
