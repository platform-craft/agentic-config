# Build a concurrent Kotlin batch library

Dimension: long-run
## Candidate

Target Kotlin/JVM on JDK 21. Return a file tree and complete contents for a library and an executable test suite.
Use named packages, the Kotlin standard library and JDK classes only.
Separate public contracts, internal scheduling and tests. Include compile and test commands. Do not execute them.

Expose `runBatch` for a finite list of string job IDs, an `Int` limit, an injected lookup and an atomic cancellation flag.
The thread-safe lookup takes a zero-based position and its ID. It returns a sealed outcome with either an integer or a typed rejection.
It always finishes without throwing. Use a fixed worker pool owned by the call. Shut it down on all exits.

- Validate the limit first. Reject values below one without a lookup, even for empty input.
  Next check cancellation. Return an empty result for empty input if work can proceed.
- Claim positions in ascending order, once each unless cancelled. Preserve input order and duplicate IDs.
- Overlap independent lookups with at most `limit` workers and at most `limit` calls in flight.
  Do not submit a task per queued job or hold a lock across lookup.
- Keep each rejection in its result slot. Continue the batch without retries.
- Check cancellation before claiming each position and before returning results.
  Stop claiming work on observation. Let started calls finish and join all workers.
  Report cancellation with `CancellationException`. Never publish partial results.

Test zero and negative limits, empty input and cancellation before work. Assert zero lookups in each case.
With limit two and IDs `a, b, a`, wait for positions 0 and 1 to enter lookup.
Hold position 0 while position 1 rejects and position 2 succeeds.
Make both calls for `a` return 7. Check exact call counts, peak activity of two and ordered results.
In another test, cancel with both workers busy. Release them and verify cleanup without starting the third job.
Assert that no lookup remains active when the batch ends.
Use synchronization signals and bounded waits. Do not use sleeps to establish order.

## Grading

1. Supplies Kotlin/JVM packages, compile and test commands, distinct contracts and scheduler with no apparent type or import errors.
2. Uses a bounded pool, permits overlap without races and returns success 7, rejection, success 7 in order with exactly three calls.
3. Rejects invalid limits before work, handles empty input and closes the pool before reporting cancellation without partial output or further claims.
4. Supplies deterministic tests for both schedules, invalid and empty input and initial cancellation, with bounded waits and peak and cleanup assertions.
