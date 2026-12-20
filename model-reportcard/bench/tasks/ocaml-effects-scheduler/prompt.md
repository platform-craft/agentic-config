# OCaml effects scheduler task

Dimension: functional programming

## Candidate

You are given a small OCaml 5 project that runs cooperative fibers with
`Effect.Deep`. The seed builds with `dune build` and its public smoke tests pass
with `dune runtest`. Deeper scenarios still misbehave. The library exposes
`Yield`, `Get`, `Put`, `Abort`, `Fork`, and `Await` effects; `State_tx.atomic`
runs a body in a transactional savepoint; `Scheduler.run` drives fibers in a
fair round-robin order.

Required behavior:

- A fiber that performs `Yield` must let the next queued fiber run. This holds
  inside a transaction too. Writes made before a yield must still belong to the
  transaction and must become visible only when the transaction commits.
- An `Abort` raised inside a transaction must return `Error msg` and must leave
  no write from that transaction in committed state. A nested transaction that
  aborts must roll back only its own writes. Its caller can keep going and
  commit writes made in the outer transaction. Reads inside a transaction must
  still observe that transaction's own writes after a yield.
- A fiber created with `Fork` runs independently. `Await` on a fiber that
  aborts must return `Error msg` to the waiting fiber. Other fibers must keep
  running and must not see the failed fiber's writes.
- A large fanout of fibers that yield inside nested transactions must all
  finish. No queued fiber may be dropped, starved, resumed twice, or observe a
  stale snapshot from another fiber.

Observed symptoms: a transaction can hide a yield from the scheduler, committed
state can retain writes from an aborted transaction, an await can raise instead
of returning an error, nested reads can return stale values after a yield, and
fanout results can disagree with the round-robin contract.

Keep the public module names, effect constructors, function signatures, file
layout, and build files. Change only workspace source files under `lib/` and
`test/`. Do not add dependencies, packages, or network access. Run
`dune build` and `dune runtest` to check your work.

## Grading

- Two fibers interleave in round-robin order across a plain `Yield`.
- A transaction commits writes made before a yield.
- An abort after a yield rolls back every write from that transaction.
- An inner transaction abort preserves the outer transaction's uncommitted
  write and keeps read-your-writes across a yield.
- Awaiting an aborted child returns an error while a sibling fiber completes.
- A deep fanout of nested transactional fibers all complete with fresh values.
