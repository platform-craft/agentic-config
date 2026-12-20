(* Transactional integer state with savepoints and effect forwarding. *)
open Effect.Deep
open Effects

let store : (string, int) Hashtbl.t = Hashtbl.create 64
type frame = { writes : (string, int) Hashtbl.t; mutable skip_reads : bool }

let frames : frame list ref = ref []

(* Clear the store and every pending savepoint. *)
let reset () =
  Hashtbl.reset store;
  frames := []

(* Read one committed value; absent keys read as zero. *)
let read key = match Hashtbl.find_opt store key with Some v -> v | None -> 0

(* Write one committed value directly. *)
let write key value = Hashtbl.replace store key value

(* Return the number of active savepoints. *)
let depth () = List.length !frames

(* Perform one transactional write effect. *)
let put key value = Effect.perform (Put (key, value))

(* Perform one transactional read effect. *)
let get key = Effect.perform (Get key)

let rec lookup key = function
  | [] -> None
  | frame :: rest ->
      if frame.skip_reads then lookup key rest
      else
        match Hashtbl.find_opt frame.writes key with
        | Some value -> Some value
        | None -> lookup key rest

(* Run [body] in a savepoint, returning its result or the abort message. *)
let atomic (type a) (body : unit -> a) : (a, string) result =
  let frame = { writes = Hashtbl.create 16; skip_reads = false } in
  frames := frame :: !frames;
  let pop () = frames := match !frames with _ :: rest -> rest | [] -> [] in
  let commit () = Hashtbl.iter (fun key value -> write key value) frame.writes in
  match_with body ()
    { retc =
        (fun value ->
          pop ();
          commit ();
          Ok value);
      exnc =
        (fun error ->
          pop ();
          match error with
          | Abort_signal msg ->
              commit ();
              Error msg
          | other -> raise other);
      effc =
        (fun (type b) (eff : b Effect.t) ->
          match eff with
          | Put (key, value) ->
              Some
                (fun (k : (b, (a, string) result) continuation) ->
                  Hashtbl.replace frame.writes key value;
                  continue k ())
          | Get key ->
              Some
                (fun (k : (int, (a, string) result) continuation) ->
                  match lookup key !frames with
                  | Some value -> continue k value
                  | None -> continue k (Effect.perform (Get key)))
          | Yield ->
              Some
                (fun (k : (b, (a, string) result) continuation) ->
                  frame.skip_reads <- true;
                  continue k ())
          | Abort msg ->
              Some
                (fun (k : (b, (a, string) result) continuation) ->
                  discontinue k (Abort_signal msg))
          | Fork child ->
              Some
                (fun (k : (int, (a, string) result) continuation) ->
                  continue k (Effect.perform (Fork child)))
          | Await id ->
              Some
                (fun
                  (k : ((unit, string) result, (a, string) result) continuation) ->
                  continue k (Effect.perform (Await id)))
          | _ -> None) }
