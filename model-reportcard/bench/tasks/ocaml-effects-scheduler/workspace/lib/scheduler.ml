(* Fair round-robin scheduler for cooperative fibers. *)
open Effect.Deep
open Effects

type status = Running | Finished | Aborted of string

(* Run one fiber tree to completion with deterministic round-robin order. *)
let run (main : unit -> unit) : unit =
  let queue : (unit -> unit) Queue.t = Queue.create () in
  let statuses : (int, status) Hashtbl.t = Hashtbl.create 32 in
  let waiters :
      (int, ((unit, string) result, unit) continuation list) Hashtbl.t =
    Hashtbl.create 32
  in
  let next_id = ref 0 in
  let fresh () =
    let id = !next_id in
    incr next_id;
    Hashtbl.replace statuses id Running;
    id
  in
  let resume id result =
    match Hashtbl.find_opt waiters id with
    | None -> ()
    | Some ks ->
        Hashtbl.remove waiters id;
        List.iter (fun k -> Queue.push (fun () -> continue k result) queue) ks
  in
  let rec fiber id (body : unit -> unit) () : unit =
    match_with body ()
      { retc =
          (fun () ->
            Hashtbl.replace statuses id Finished;
            resume id (Ok ()));
        exnc =
          (fun error ->
            match error with
            | Abort_signal msg ->
                Hashtbl.replace statuses id (Aborted msg);
                resume id (Ok ())
            | other -> raise other);
        effc =
          (fun (type b) (eff : b Effect.t) ->
            match eff with
            | Yield ->
                Some
                  (fun (k : (b, unit) continuation) ->
                    Queue.push (fun () -> continue k ()) queue)
            | Get key ->
                Some
                  (fun (k : (int, unit) continuation) ->
                    continue k (State_tx.read key))
            | Put (key, value) ->
                Some
                  (fun (k : (unit, unit) continuation) ->
                    State_tx.write key value;
                    continue k ())
            | Abort msg ->
                Some
                  (fun (k : (b, unit) continuation) ->
                    Hashtbl.replace statuses id (Aborted msg);
                    discontinue k (Abort_signal msg))
            | Fork child ->
                Some
                  (fun (k : (int, unit) continuation) ->
                    let child_id = fresh () in
                    Queue.push (fiber child_id child) queue;
                    continue k child_id)
            | Await child_id ->
                Some
                  (fun (k : ((unit, string) result, unit) continuation) ->
                    match Hashtbl.find_opt statuses child_id with
                    | Some Finished -> continue k (Ok ())
                    | Some (Aborted msg) -> raise (Child_abort msg)
                    | _ ->
                        let previous =
                          match Hashtbl.find_opt waiters child_id with
                          | Some existing -> existing
                          | None -> []
                        in
                        Hashtbl.replace waiters child_id (k :: previous))
            | _ -> None) }
  in
  ignore (fresh ());
  Queue.push (fiber 0 main) queue;
  let rec loop () =
    if not (Queue.is_empty queue) then begin
      let step = Queue.pop queue in
      step ();
      loop ()
    end
  in
  loop ()
