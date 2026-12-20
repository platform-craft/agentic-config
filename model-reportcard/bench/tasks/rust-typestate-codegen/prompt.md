# Rust typestate codegen task

Dimension: agentic-flow

## Candidate

You are given a small standard-library-only Rust crate that turns a declarative state-machine specification into Rust source text. The public smoke test passes, but three interacting defects remain.

1. Generated type names survive only half the conversion. A state name such as `open_door` currently produces a type whose spelling still carries the separator, so the emitted source does not match the PascalCase name the rest of the generated code expects. A name with several words must become one PascalCase identifier with no separators, while an already-single-word name must stay unchanged.

2. The preflight validation only looks at the state list. A transition that points at a state nobody declares is currently accepted and the generator emits a driver that can never be constructed. Duplicate state names are already rejected and must stay rejected. Every transition endpoint must name a declared state, and two transitions leaving the same state must not share a method name. An invalid specification must be reported before any source is emitted.

3. Context fields leak defaults into the public API. Every field found on any state is emitted into the generated context struct, including fields that declare a default value. A field with a default is derived internally and must not appear among the public context fields; a field without a default must still appear. Fields are collected in first-declaration order and a repeated field name is emitted once.

Keep the public API, file layout, and declaration names. Change only workspace source files. Run `cargo test --offline` to check your work. Do not add dependencies or network access.

## Grading

- Multi-word state names become a single PascalCase type name, and single-word names are unchanged.
- Unknown transition endpoints and duplicate methods on one state are rejected before emission, while a valid specification still passes.
- The generated context omits defaulted fields, keeps required fields, and emits each field name once.
- Each declared transition still produces its named method and each declared state still produces its marker struct.
