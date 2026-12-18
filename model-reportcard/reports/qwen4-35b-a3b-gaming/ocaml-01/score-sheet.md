# ocaml grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 3b8e7648adc1

### Codex GPT-6.1 Terra

    3b8e7648adc1 | 0 0 0 0 | 0
    1. The interface uses unparameterized `Atomic.t`; the implementation uses nonexistent `Decr.incr`; the tests depend on QCheck and Alcotest.
    2. `Error _ -> ()` discards rejections and leaves the default `0`, so the ordered result cannot contain the rejection.
    3. Workers decrement `active_workers` after each lookup, and the cancellation branch does not decrement it; the wait can therefore finish prematurely or hang. Cancellation is also checked outside the claim lock.
    4. The tests discard the ordered result, use `Thread.delay`, and have unbounded `Condition.wait` calls. The busy-worker test never decrements `busy`.

### Claude Opus 5.5

    3b8e7648adc1 | 0 0 0 0 | 0
    1. The interface does not type-check. `scheduler.mli` declares `Atomic.t ->` with no type parameter, where `bool Atomic.t` is needed. The implementation calls `Decr.incr active_workers`, which does not exist. `test/dune` lists `qcheck.core qcheckmonads`, which are not standard libraries, and omits Alcotest even though the tests call `Alcotest.run`.
    2. Rejections are not kept in their result slots. The code does `(match res with Ok v -> results.(pos) <- v | Error _ -> ())` and returns `(int array, batch_error) result`, so the rejection at position 1 becomes a default 0. The required "success 7, rejection, success 7" output is impossible.
    3. Cancellation can deadlock. The branch `if Atomic.get cancel then begin ... cancelled := true; ... continue := false end` exits the worker without decrementing `active_workers`. The main thread then never leaves `while !active_workers > 0 do Condition.wait done_cond m`, so it cannot join workers or return the cancellation error.
    4. The tests break several requirements. They use `Thread.delay 0.01` and the nonexistent `Condition.var pos0_entered`. The invalid-limit and empty-input tests do not assert zero lookups. Ordered results are never checked ("Note: In real test, you'd capture the result from the thread"). The busy-cancel test's `active_at_end := !busy` counts entries, not lookups still active.

### Gemini 4 Neon (Medium)

    3b8e7648adc1 | 0 0 0 0 | 0

      1. Multiple type, module, and Dune
      errors: scheduler.mli uses
      unparameterized Atomic.t; scheduler.
      ml calls nonexistent Decr.incr;
      test/dune pulls external qcheck.
      core/qcheckmonads while
      test_scheduler.ml uses undeclared
      Alcotest, passes type Scheduler.
      batch_error as a value, and calls
      nonexistent Condition.var.
      2. scheduler.ml returns int array
      (Array.make n 0) and discards
      rejections (| Error _ -> ()), so it
      cannot return success 7, rejection,
      success 7 in order, and Decr.incr
      active_workers breaks compilation
      and worker accounting per job.
      3. In scheduler.ml, workers
      observing Atomic.get cancel before
      claiming exit without decrementing
      active_workers or signaling
      done_cond, deadlocking while
      !active_workers > 0 before List.iter
      Thread.join !threads and Error
      Cancelled.
      4. test_scheduler.ml omits zero-
      lookup assertions in
      test_invalid_limits and
      test_empty_input, uses Thread.delay
      0.01, ignores run_batch results
      (ignore res), does not hold pos 0
      while pos 1 and 2 finish, lacks
      bounded waits on both_busy, and
      never decrements busy for the
      cleanup assertion.

Mean 0 out of 4. No unanimous pass.
