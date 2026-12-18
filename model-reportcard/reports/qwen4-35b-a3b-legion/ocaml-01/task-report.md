# ocaml on legion

**Relaxed-control nonproduction trial l15.** Effective tool and history isolation remain unverified.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/ocaml.md) · [Score sheet](score-sheet.md)

Incomplete. The client hit its output limit. A length stop does not prove context exhaustion. No approval.
Started 2026-12-18T13:21:12+00:00. Stop recorded 2026-12-18T13:24:17+00:00. Time through detection 185 s.
Task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Listed assets in order are none. OpenCode 2.5.1 recorded 2 assistant events across 1 teacher dispatches. No additional teacher dispatch followed the stop.
Automatic follow-up output is excluded. No submitted commands, code or tests ran.
Energy and orchestration usage are unavailable. No candidate permission prompts were answered.

Dispatch 1 · 8fc32a0f1ed70d5d 2026-12-18T13:21:12+00:00

## Assistant event 1

Recorded `legion/Qwen4-35B-A3B`, finish `length`. Token counters from OpenCode are `{"input": 840, "output": 2048, "reasoning": 6144, "cache": {"read": 0, "write": 0}}`.

    Target: OCaml 5, Dune 3, threads-only scheduling core. The library never blocks inside a mutex while a lookup runs; workers claim positions with an atomic fetch-and-add, and every claim slot is guarded by a monotone check so cancellation is observed per position and never published partially.

    ## File tree

    ```
    .
    ├── dune-project
    ├── bin/
    │   ├── dune
    │   └── main.ml
    ├── lib/
    │   ├── dune
    │   ├── job_batch.ml
    │   └── job_batch.mli
    └── test/
        ├── dune
        └── test_job_batch.ml
    ```

    ## dune-project

    ```
    (lang dune 3.0)
    (name job_batch)
    ```

    ## lib/dune

    ```
    (library
     (name job_batch)
     (public_name job_batch)
     (libraries threads.posix))
    ```

    ## lib/job_batch.mli

    ```ocaml
    (** Finite concurrent batch scheduler.

        A batch runs user-supplied lookup calls over a fixed array of job IDs.
        At most [limit] lookups are in flight at any moment. Positions are
        claimed strictly in ascending order, each exactly once, and results
        are written back into the caller-visible slots regardless of the order
        in which lookups finish.

        The injected [lookup] must be thread-safe: it can be invoked
        concurrently from up to [limit] worker threads. It is allowed to block
        (for example on I/O or synchronization primitives); the scheduler
        never holds any of its internal locks across a lookup call.

        Cancellation is cooperative and one-way: once the flag is set it is
        never cleared. The scheduler checks it before every claim and before
        publishing results, but a lookup that has already started is always
        allowed to run to completion. *)

    type rejection =
      | Reject of string
      (** A per-job rejection returned by [lookup]. Kept in the result slot;
          the batch continues. *)

    type error =
      | Invalid_limit of int
      (** [limit] was less than one. No lookups were started. *)
      | Cancelled
      (** Cancellation was observed before or during the batch. No partial
          results are returned. *)

    type 'a outcome = ('a, error) result

    val run_batch :
      jobs:string array ->
      limit:int ->
      lookup:(int -> string -> (int, rejection) result) ->
      cancel:bool Atomic.t ->
      (int, rejection) result array outcome
    (** [run_batch ~jobs ~limit ~lookup ~cancel] runs the batch.

        Validation order:
        {ol li [limit < 1] yields [Error (Invalid_limit limit)] immediately,
        with zero lookups, even when [jobs] is empty. li If [cancel] is
        already set, yields [Error Cancelled] with zero lookups, even when
        [jobs] is empty. li Otherwise an empty [jobs] yields
        [Ok [||]].}

        On success the result has the same length as [jobs] and slot [i]
        holds the outcome of [lookup i jobs.(i)], preserving input order and
        duplicate IDs. Rejections stay in their slots and are never retried.

        If cancellation is observed mid-flight, the batch stops claiming new
        positions, lets already-started lookups finish, joins all workers,
        and returns [Error Cancelled]. *)
    ```

    ## lib/job_batch.ml

    ```ocaml
    type rejection = Reject of string

    type error =
      | Invalid_limit of int
      | Cancelled

    type 'a outcome = ('a, error) result

    let run_batch ~jobs ~limit ~lookup ~cancel =
      if limit < 1 then Error (Invalid_limit limit)
      else if Atomic.get cancel then Error Cancelled
      else
        let n = Array.length jobs in
        if n = 0 then Ok [||]
        else
          let worker_count = min limit n in
          (* Monotone claim counter. [fetch_and_add] guarantees each position
             is handed to exactly one worker, in ascending order. *)
          let next = Atomic.make 0 in
          (* Positions already claimed. Used only to detect the "cancelled
             while busy" transition for the final error; never used to
             serialize lookups. *)
          let started = Atomic.make 0 in
          let results = Array.make n (Error (Reject "not-run")) in
          let worker () =
            let rec loop () =
              if Atomic.get cancel then ()
              else
                let pos = Atomic.fetch_and_add next 1 in
                if pos >= n then ()
                else begin
                  Atomic.incr started;
                  (* Lookup runs with no scheduler lock held. *)
                  results.(pos) <- lookup pos jobs.(pos);
                  loop ()
                end
            in
            loop ()
          in
          let threads =
            Array.init worker_count (fun _ -> Thread.create worker ())
          in
          Array.iter Thread.join threads;
          if Atomic.get cancel || Atomic.get started < n then Error Cancelled
          else Ok results
    ```

    ## bin/dune

    ```
    (executable
     (name main)
     (libraries job_batch threads.posix))
    ```

    ## bin/main.ml

    ```ocaml
    let () =
      let jobs = [| "alpha"; "beta"; "gamma"; "delta" |] in
      let cancel = Atomic.make false in
      let lookup pos id =
        Ok (String.length id + pos)
      in
      match Job_batch.run_batch ~jobs ~limit:2 ~lookup ~cancel with
      | Error (Job_batch.Invalid_limit l) ->
          Printf.printf "invalid limit: %d\n" l
      | Error Job_batch.Cancelled ->
          Printf.print "cancelled\n"
      | Ok results ->
          Array.iteri
            (fun i r ->
              match r with
              | Ok v -> Printf.printf "slot %d -> %d\n" i v
              | Error (Job_batch.Reject msg) ->
                  Printf.printf "slot %d -> reject: %s\n" i msg)
            results
    ```

    ## test/dune

    ```
    (executable
     (name test_job_batch)
     (libraries job_batch threads.posix))
    ```

    ## test/test_job_batch.ml

    ```ocaml
    (* Test-only synchronization helpers. Ordering is established purely by
       signals and bounded waits; no sleeps are used to sequence events. *)

    type gate =
      { mutable entered : int
      ; m : Mutex.t
      ; cv : Condition.t
      ; open_ : bool
      ; mutable closed : bool
      }

    let make_gate () =
      { entered = 0; m = Mutex.create (); cv = Condition.create (); open_ = false; closed = false }

    let gate_open g =
      Mutex.lock g.m;
      g.open_ <- true;
      Condition.broadcast g.cv;
      Mutex.unlock g.m

    let gate_wait g =
      Mutex.lock g.m;
      (while not g.open_ && not g.closed do
         Condition.wait g.cv g.m
       done);
      Mutex.unlock g.m

    let wait_entered g k =
      Mutex.lock g.m;
      (while g.entered < k do
         Condition.wait g.cv g.m
       done);
      Mutex.unlock g.m

    let count_signal g =
      Mutex.lock g.m;
      g.entered <- g.entered + 1;
      Condition.broadcast g.cv;
      Mutex.unlock g.m

    let busy = Atomic.make 0
    let peak = Atomic.make 0
    let total = Atomic.make 0
    let active_at_exit = ref 0

    let with_activity f =
      let cur = Atomic.fetch_and_add busy 1 + 1 in
      let _ = Atomic.max peak cur in
      Fun.protect
        ~finally:(fun () -> ignore (Atomic.fetch_and_add busy (-1)))
        f

    let reset_counters () =
      Atomic.set busy 0;
      Atomic.set peak 0;
      Atomic.set total 0;
      active_at_exit := 0

    let assert_eq_int name expected actual =
      if expected <> actual then
        Printf.eprintf "%s: expected %d, got %d\n%!" name expected actual
      else Printf.printf "%s ok\n%!" name

    let assert_true name b =
      if not b then Printf.eprintf "%s: expected true\n%!" name
      else Printf.printf "%s ok\n%!" name

    (* ---- validation before any work ---- *)

    let test_zero_limit () =
      reset_counters ();
      let jobs = [| "a"; "b" |] in
      let cancel = Atomic.make false in
      let lookup _ _ =
        Atomic.incr total;
        Ok 1
      in
      match Job_batch.run_batch ~jobs ~limit:0 ~lookup ~cancel with
      | Error (Job_batch.Invalid_limit 0) -> ()
      | _ -> assert_false "zero-limit error"
      ; assert_eq_int "zero-limit lookups" 0 (Atomic.get total)

    let test_negative_limit () =
      reset_counters ();
      let jobs = [| "a" |] in
      let cancel = Atomic.make false in
      let lookup _ _

## Assistant event 2

Recorded `legion/Qwen4-35B-A3B`, finish `unconfirmed`. Token counters from OpenCode are `{}`.
