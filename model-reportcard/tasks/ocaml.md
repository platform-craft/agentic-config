# Build a concurrent OCaml batch library

Dimension: long-run
## Candidate

Target OCaml 5. Return a Dune file tree and complete contents for a library and a test executable.
Use only the standard library and bundled threads and Unix libraries.
Separate the public `.mli` contract, scheduling implementation and tests. Include a test command. Do not execute it.

Expose `run_batch` for a finite array of string job IDs, an `int` limit, an injected lookup and an atomic cancellation flag.
The thread-safe lookup takes a zero-based position and its ID. It returns `(int, rejection) result`.
It always finishes without raising. Use system threads. Distinguish batch errors from individual rejections with typed results.

- Validate the limit first. Reject values below one without a lookup, even for empty input.
  Next check cancellation. Return an empty result for empty input if work can proceed.
- Claim positions in ascending order, once each unless cancelled. Preserve input order and duplicate IDs.
- Overlap independent lookups with at most `limit` workers and at most `limit` calls in flight.
  Do not spawn a thread per queued job or hold a lock across lookup.
- Keep each rejection in its result slot. Continue the batch without retries.
- Check cancellation before claiming each position and before returning results.
  Stop claiming work on observation. Let started calls finish and join all workers.
  Return a distinct cancellation error. Never publish partial results.

Test zero and negative limits, empty input and cancellation before work. Assert zero lookups in each case.
With limit two and IDs `a, b, a`, wait for positions 0 and 1 to enter lookup.
Hold position 0 while position 1 rejects and position 2 succeeds.
Make both calls for `a` return 7. Check exact call counts, peak activity of two and ordered results.
In another test, cancel with both workers busy. Release them and verify cleanup without starting the third job.
Assert that no lookup remains active when the batch ends.
Use synchronization signals and bounded waits. Do not use sleeps to establish order.

## Grading

1. Supplies Dune configuration, matching interface and implementation, tests and command with no apparent type or module errors.
2. Uses bounded system threads, permits overlap without races and returns success 7, rejection, success 7 in order with exactly three calls.
3. Rejects invalid limits before work, handles empty input and joins workers before returning cancellation without partial output or further claims.
4. Supplies deterministic tests for both schedules, invalid and empty input and initial cancellation, with bounded waits and peak and cleanup assertions.
