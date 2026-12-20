(* Public smoke tests: basic scheduling, commit, and child completion. *)
open Effects

let fail message = prerr_endline ("PUBLIC FAIL: " ^ message); exit 1

let check condition message = if not condition then fail message

let () =
  State_tx.reset ();
  let trace = ref [] in
  Scheduler.run (fun () ->
      let _ =
        Effect.perform
          (Fork
             (fun () ->
               trace := "child" :: !trace;
               Effect.perform Yield;
               trace := "child-end" :: !trace))
      in
      trace := "main" :: !trace;
      Effect.perform Yield;
      trace := "main-end" :: !trace);
  check (List.rev !trace = [ "main"; "child"; "main-end"; "child-end" ])
    "yield order";
  State_tx.reset ();
  Scheduler.run (fun () ->
      let result = State_tx.atomic (fun () -> State_tx.put "x" 3) in
      check (result = Ok ()) "atomic ok");
  check (State_tx.read "x" = 3) "atomic commit";
  State_tx.reset ();
  Scheduler.run (fun () ->
      let child = Effect.perform (Fork (fun () -> State_tx.put "y" 8)) in
      check (Effect.perform (Await child) = Ok ()) "await ok");
  check (State_tx.read "y" = 8) "child state";
  print_endline "public smoke tests passed"
