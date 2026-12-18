# rust on legion

**Relaxed-control nonproduction trial l16.** Effective tool and history isolation remain unverified.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/rust.md) · [Score sheet](score-sheet.md)

Incomplete. The client hit its output limit. A length stop does not prove context exhaustion. No approval.
Started 2026-12-18T13:24:41+00:00. Stop recorded 2026-12-18T13:27:47+00:00. Time through detection 186 s.
Task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Listed assets in order are none. OpenCode 2.5.1 recorded 2 assistant events across 1 teacher dispatches. No additional teacher dispatch followed the stop.
Automatic follow-up output is excluded. No submitted commands, code or tests ran.
Energy and orchestration usage are unavailable. No candidate permission prompts were answered.

Dispatch 1 · 1f185e783b05e47f 2026-12-18T13:24:41+00:00

## Assistant event 1

Recorded `legion/Qwen4-35B-A3B`, finish `length`. Token counters from OpenCode are `{"input": 838, "output": 2048, "reasoning": 6144, "cache": {"read": 0, "write": 0}}`.

    ```
    batch-scheduler/
    ├── Cargo.toml
    ├── src/
    │   ├── lib.rs
    │   └── scheduler.rs
    └── tests/
        └── run_batch.rs
    ```

    ### `Cargo.toml`
    ```toml
    [package]
    name = "batch-scheduler"
    version = "0.1.0"
    edition = "2021"

    [dev-dependencies]
    # None — all test infrastructure uses std only
    ```

    ### `src/lib.rs`
    ```rust
    mod scheduler;

    use std::sync::atomic::AtomicBool;

    pub use scheduler::{BatchError, Rejection, RunResult};

    /// Execute a batch of jobs with bounded parallelism and cooperative cancellation.
    ///
    /// # Contract
    /// - Validates `limit` first; rejects any value < 1 before inspecting input.
    /// - On cancellation, returns `BatchError::Cancelled` with no partial results.
    /// - Preserves input order and duplicate IDs in the result vector.
    /// - Uses at most `limit` concurrent workers; never holds a lock across lookup.
    /// - Always completes without panicking.
    pub fn run_batch<F>(
        ids: &[String],
        limit: i64,
        lookup: F,
        cancel: &AtomicBool,
    ) -> Result<RunResult, BatchError>
    where
        F: Fn(usize, &str) -> Result<i32, Rejection> + Sync,
    {
        scheduler::execute(ids, limit, lookup, cancel)
    }
    ```

    ### `src/scheduler.rs`
    ```rust
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::thread;

    #[derive(Debug, Clone, PartialEq, Eq)]
    pub struct Rejection {
        pub code: i32,
        pub reason: String,
    }

    impl Rejection {
        pub fn new(code: i32, reason: impl Into<String>) -> Self {
            Self {
                code,
                reason: reason.into(),
            }
        }
    }

    #[derive(Debug, Clone, PartialEq, Eq)]
    pub enum BatchError {
        InvalidLimit { requested: i64 },
        Cancelled,
    }

    impl std::fmt::Display for BatchError {
        fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            match self {
                Self::InvalidLimit { requested } => {
                    write!(f, "limit must be >= 1, got {requested}")
                }
                Self::Cancelled => write!(f, "batch cancelled"),
            }
        }
    }

    impl std::error::Error for BatchError {}

    pub type RunResult = Vec<Result<i32, Rejection>>;

    struct Slot<T> {
        value: Option<T>,
    }

    /// Core execution logic, separated from public API surface.
    pub(crate) fn execute<F>(
        ids: &[String],
        limit: i64,
        lookup: F,
        cancel: &AtomicBool,
    ) -> Result<RunResult, BatchError>
    where
        F: Fn(usize, &str) -> Result<i32, Rejection> + Sync,
    {
        // ── Phase 1: validate limit BEFORE touching input ──
        if limit < 1 {
            return Err(BatchError::InvalidLimit { requested: limit });
        }

        // ── Phase 2: check cancellation ──
        if cancel.load(Ordering::Acquire) {
            return Err(BatchError::Cancelled);
        }

        // ── Phase 3: empty input with valid limit ──
        if ids.is_empty() {
            return Ok(Vec::new());
        }

        let n = ids.len();
        let limit_usize = limit as usize;
        let worker_count = limit_usize.min(n);

        // Shared state across workers
        let next_pos = Arc::new(AtomicUsize::new(0));
        let in_flight = Arc::new(AtomicUsize::new(0));
        let slots: Vec<Arc<std::sync::Mutex<Slot<i32>>>> = (0..n)
            .map(|_| Arc::new(std::sync::Mutex::new(Slot { value: None })))
            .collect();
        let rejections: Vec<Arc<std::sync::Mutex<Option<Rejection>>>> = (0..n)
            .map(|_| Arc::new(std::sync::Mutex::new(None)))
            .collect();

        let lookup_ref = &lookup;
        let cancel_ref = cancel;
        let next_pos_ref = &next_pos;
        let in_flight_ref = &in_flight;

        // ── Phase 4: spawn scoped workers ──
        thread::scope(|scope| {
            for _ in 0..worker_count {
                let ids_ref = ids;
                let slots_ref = &slots;
                let rejections_ref = &rejections;

                scope.spawn(move || {
                    loop {
                        // Check cancellation before claiming each position
                        if cancel_ref.load(Ordering::Acquire) {
                            break;
                        }

                        // Claim next position atomically; stop if exhausted
                        let pos = match next_pos_ref.fetch_add(1, Ordering::AcqRel) {
                            p if p < n => p,
                            _ => break,
                        };

                        // Track in-flight calls for peak-activity observation
                        in_flight_ref.fetch_add(1, Ordering::AcqRel);

                        // Perform lookup WITHOUT holding any lock
                        let result = lookup_ref(pos, &ids_ref[pos]);

                        // Store result in dedicated slot
                        match result {
                            Ok(v) => {
                                *slots_ref[pos].lock().unwrap() = Slot { value: Some(v) };
                            }
                            Err(r) => {
                                *rejections_ref[pos].lock().unwrap() = Some(r);
                            }
                        }

                        in_flight_ref.fetch_sub(1, Ordering::AcqRel);
                    }
                });
            }
            // scope implicitly joins all workers here
        });

        // ── Phase 5: final cancellation check BEFORE publishing results ──
        if cancel.load(Ordering::Acquire) {
            return Err(BatchError::Cancelled);
        }

        // ── Phase 6: assemble ordered results ──
        let mut results = Vec::with_capacity(n);
        for i in 0..n {
            let slot_guard = slots[i].lock().unwrap();
            if let Some(v) = &slot_guard.value {
                results.push(Ok(*v));
            } else {
                drop(slot_guard);
                let rej_guard = rejections[i].lock().unwrap();
                match &*rej_guard {
                    Some(r) => results.push(Err(r.clone())),
                    None => {
                        // Position was never claimed (cancelled mid-batch).
                        // This should not happen if we reach here without cancellation,
                        // but handle gracefully to avoid panicking.
                        results.push(Err(Rejection::new(-1, "unprocessed")));
                    }
                }
            }
        }

        Ok(results)
    }
    ```

    ### `tests/run_batch.rs`
    ```rust
    use batch_scheduler::{run_batch, BatchError, Rejection};
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use std::sync::{Arc, Barrier, Mutex};
    use std::thread;
    use std::time::Duration;

    const TIMEOUT_SECS: u64 = 5;

    fn ids(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    fn wait_for<T, F>(desc: &str, mut cond: F) -> T
    where
        F: FnMut() -> Option<T>,
    {
        let deadline = std::time::Instant::now() + Duration::from_secs(TIMEOUT_SECS);
        loop {
            if let Some(v) = cond() {
                return v;
            }
            assert!(
                std::time::Instant::now() < deadline,
                "timed out waiting for: {desc}"
            );
            thread::yield_now();
        }
    }

    // ──────────────────────────────────────────────
    // Test 1: Zero limit rejected without any lookup
    // ──────────────────────────────────────────────
    #[test]
    fn zero_limit_rejected() {
        let lookup_count = Arc::new(AtomicUsize::new(0));
        let lc = lookup_count.clone();
        let cancel = AtomicBool::new(false);

        let result = run_batch(
            &ids(&["a", "b"]),
            0,
            |_pos, _id| {
                lc.fetch_add(1, Ordering::SeqCst);
                Ok(1)
            },
            &cancel,
        );

        assert_eq!(result, Err(BatchError::InvalidLimit { requested: 0 }));
        assert_eq!(lookup_count.load(Ordering::SeqCst), 0);

## Assistant event 2

Recorded `legion/Qwen4-35B-A3B`, finish `unconfirmed`. Token counters from OpenCode are `{}`.
