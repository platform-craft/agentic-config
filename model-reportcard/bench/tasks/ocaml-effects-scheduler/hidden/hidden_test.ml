(* Hidden behavior checks for the cooperative effect scheduler. *)
open Effects

let emit name passed detail =
  if passed then print_endline ("CHECK " ^ name ^ " PASS")
  else print_endline ("CHECK " ^ name ^ " FAIL " ^ detail)

let check name condition detail = emit name condition detail

let check_yield () =
  State_tx.reset ();
  let trace = ref [] in
  Scheduler.run (fun () ->
      let _ =
        Effect.perform
          (Fork
             (fun () ->
               trace := "c1" :: !trace;
               Effect.perform Yield;
               trace := "c2" :: !trace))
      in
      trace := "p1" :: !trace;
      Effect.perform Yield;
      trace := "p2" :: !trace);
  let actual = String.concat "," (List.rev !trace) in
  check "cooperative_yield_interleaving" (actual = "p1,c1,p2,c2")
    ("trace=" ^ actual)

let check_commit () =
  State_tx.reset ();
  Scheduler.run (fun () ->
      let child =
        Effect.perform
          (Fork
             (fun () ->
               State_tx.put "marker" 1;
               Effect.perform Yield))
      in
      ignore
        (State_tx.atomic (fun () ->
             State_tx.put "value" 1;
             Effect.perform Yield;
             let seen = State_tx.get "marker" in
             State_tx.put "seen" seen));
      ignore (Effect.perform (Await child)));
  let value = State_tx.read "value" in
  let seen = State_tx.read "seen" in
  check "atomic_commit_persists_across_yield" (value = 1 && seen = 1)
    ("value=" ^ string_of_int value ^ " seen=" ^ string_of_int seen)

let check_abort () =
  State_tx.reset ();
  let result = ref (Ok ()) in
  Scheduler.run (fun () ->
      ignore
        (Effect.perform
           (Fork
              (fun () ->
                Effect.perform Yield;
                State_tx.put "bystander" 1)));
      result :=
        State_tx.atomic (fun () ->
            State_tx.put "leak" 7;
            Effect.perform Yield;
            Effects.abort "stop";
            State_tx.put "never" 9));
  let leak = State_tx.read "leak" in
  let never = State_tx.read "never" in
  check "atomic_abort_after_yield_rolls_back"
    (!result = Error "stop" && leak = 0 && never = 0)
    ("result=" ^ (match !result with Error m -> m | Ok () -> "ok")
    ^ " leak=" ^ string_of_int leak ^ " never=" ^ string_of_int never)

let check_nested () =
  State_tx.reset ();
  let result = ref (Ok ()) in
  let observed = ref (-1) in
  Scheduler.run (fun () ->
      result :=
        State_tx.atomic (fun () ->
            State_tx.put "outer" 5;
            ignore
              (State_tx.atomic (fun () ->
                   State_tx.put "inner" 9;
                   Effect.perform Yield;
                   observed := State_tx.get "inner";
                   Effects.abort "inner"));
            State_tx.put "outer_after" 1));
  let outer = State_tx.read "outer" in
  let inner = State_tx.read "inner" in
  check "nested_atomic_inner_abort_preserves_outer"
    (!result = Ok () && outer = 5 && inner = 0 && !observed = 9)
    ("outer=" ^ string_of_int outer ^ " inner=" ^ string_of_int inner
    ^ " observed=" ^ string_of_int !observed)

let check_fork_abort () =
  State_tx.reset ();
  let observed = ref None in
  let crashed = ref "" in
  (try
     Scheduler.run (fun () ->
         let child = Effect.perform (Fork (fun () -> Effects.abort "boom")) in
         let _ = Effect.perform (Fork (fun () -> State_tx.put "other" 1)) in
         Effect.perform Yield;
         observed := Some (Effect.perform (Await child)))
   with Child_abort msg -> crashed := msg);
  let other = State_tx.read "other" in
  check "fork_await_child_abort_returns_error"
    (!crashed = "" && !observed = Some (Error "boom") && other = 1)
    ("crash=" ^ !crashed ^ " other=" ^ string_of_int other)

let check_fanout () =
  State_tx.reset ();
  let count = 24 in
  let results = Array.make count (-1) in
  Scheduler.run (fun () ->
      let children =
        Array.init count (fun index ->
            Effect.perform
              (Fork
                 (fun () ->
                   State_tx.put "started" (State_tx.get "started" + 1);
                   ignore
                     (State_tx.atomic (fun () ->
                          Effect.perform Yield;
                          results.(index) <- State_tx.get "started";
                          State_tx.put ("key" ^ string_of_int index) index)))))
      in
      Array.iter (fun child -> ignore (Effect.perform (Await child))) children);
  let good = ref true in
  for index = 0 to count - 1 do
    if results.(index) <> count then good := false;
    if State_tx.read ("key" ^ string_of_int index) <> index then good := false
  done;
  check "deep_fiber_fanout_completion" !good
    ("first=" ^ string_of_int results.(0) ^ " last="
    ^ string_of_int results.(count - 1))

let () =
  check_yield ();
  check_commit ();
  check_abort ();
  check_nested ();
  check_fork_abort ();
  check_fanout ()
