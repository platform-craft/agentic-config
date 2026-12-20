(* Cooperative effects shared by the state transaction and scheduler. *)
type _ Effect.t +=
  | Yield : unit Effect.t
  | Get : string -> int Effect.t
  | Put : string * int -> unit Effect.t
  | Abort : string -> 'a Effect.t
  | Fork : (unit -> unit) -> int Effect.t
  | Await : int -> (unit, string) result Effect.t

(* Internal signal used to unwind a fiber that performs [Abort]. *)
exception Abort_signal of string

(* Internal signal used when a parent awaits a failed child. *)
exception Child_abort of string

(* Perform an abort effect with a unit result. *)
let abort (msg : string) : unit = Effect.perform (Abort msg)
