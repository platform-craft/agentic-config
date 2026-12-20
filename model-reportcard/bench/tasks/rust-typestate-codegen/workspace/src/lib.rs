//! Standard-library-only typestate driver generator.

pub mod emit;
pub mod spec;

pub use emit::{emit_state_machine, state_type, validate_spec, EmitError};
pub use spec::{Field, State, StateMachine, Transition};
