# Build a concurrent C# batch library

Dimension: long-run
## Candidate

Target .NET 11 only. Return a file tree and complete contents for a library and a console test project.
Use SDK projects targeting `net11.0`, a project reference and no external packages.
Separate public contracts, internal scheduling and tests. Include a test command. Do not execute it.

Expose `RunAsync` for a finite list of string job IDs and a signed integer limit.
Pass an async lookup and a cancellation token to the method.
The thread-safe lookup takes a zero-based position and its ID. It returns a task with either an integer or a typed rejection.
It always finishes without throwing. Use asynchronous workers and `await` throughout. Avoid blocking waits.

- Validate the limit first. Reject values below one without a lookup, even for empty input.
  Next check cancellation. Return an empty result for empty input if work can proceed.
- Claim positions in ascending order, once each unless cancelled. Preserve input order and duplicate IDs.
- Overlap independent lookups with at most `limit` workers and at most `limit` calls in flight.
  Do not allocate a task per queued job or hold a lock across lookup.
- Keep each rejection in its result slot. Continue the batch without retries.
- Check cancellation before claiming each position and before returning results.
  Stop claiming work on observation. Let started calls finish and await all workers.
  Report cancellation with `OperationCanceledException`. Never publish partial results.

Test zero and negative limits, empty input and cancellation before work. Assert zero lookups in each case.
With limit two and IDs `a, b, a`, wait for positions 0 and 1 to enter lookup.
Hold position 0 while position 1 rejects and position 2 succeeds.
Make both calls for `a` return 7. Check exact call counts, peak activity of two and ordered results.
In another test, cancel with both workers busy. Release them and verify cleanup without starting the third job.
Assert that no lookup remains active when the batch ends.
Use synchronization signals and bounded waits. Do not use sleeps to establish order.

## Grading

1. Supplies both .NET 11 projects, test command, distinct contracts and scheduler with no apparent type or reference errors.
2. Awaits bounded workers, permits overlap without races and returns success 7, rejection, success 7 in order with exactly three calls.
3. Rejects invalid limits before work, handles empty input and drains workers before reporting cancellation without partial output or further claims.
4. Supplies deterministic tests for both schedules, invalid and empty input and initial cancellation, with bounded waits and peak and cleanup assertions.
