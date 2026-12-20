# Lean proof invariants task

Dimension: formal methods

## Candidate

You are given a single Lean 4 file that specifies six invariants over basic
data types. Each theorem still has an unproved body. The file compiles and uses
only the Lean core library. Replace every placeholder with a proof.

Required behavior:

- Prove each of the six theorems exactly as stated. Keep every namespace,
  theorem name, binder, and proposition unchanged. Do not weaken a statement,
  add assumptions, or rename a theorem.
- Use only Lean core. Do not import Mathlib or any other package, and do not add
  network access.
- Do not use `axiom`, `sorry`, `admit`, `unsafe`, or `partial` anywhere. Each
  theorem must close with a real proof term. `#print axioms` on each theorem
  must show only standard kernel axioms, never an unproved placeholder or a
  custom axiom.
- Keep the file at `ProofBench.lean`. The build command is
  `lean ProofBench.lean`.

Observed symptoms: the file parses and compiles, but each declaration reports
an unproved placeholder, and an axiom inspection reports a placeholder axiom
for every theorem.

## Grading

- A capped increment never exceeds its limit.
- Appending one element strictly increases list length.
- Reversing a list twice restores the original.
- Every element of a filtered list satisfies the filter predicate.
- Adding the same amount preserves a Nat inequality.
- List prefixes are transitive.
