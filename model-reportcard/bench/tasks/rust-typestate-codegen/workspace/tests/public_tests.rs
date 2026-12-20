use typestate_codegen::spec::{Field, State, StateMachine, Transition};
use typestate_codegen::{emit_state_machine, state_type, validate_spec};

fn sample() -> StateMachine {
    StateMachine {
        name: String::from("door"),
        states: vec![
            State {
                name: String::from("idle"),
                fields: vec![Field {
                    name: String::from("retries"),
                    ty: String::from("u8"),
                    default: None,
                }],
            },
            State {
                name: String::from("busy"),
                fields: Vec::new(),
            },
        ],
        transitions: vec![Transition {
            from: String::from("idle"),
            to: String::from("busy"),
            method: String::from("start"),
        }],
    }
}

#[test]
fn smoke_checks() {
    assert_eq!(state_type("idle"), "Idle");
    assert!(validate_spec(&sample()).is_ok());
    let text = emit_state_machine(&sample()).expect("valid spec must emit");
    assert!(text.contains("pub struct Idle { pub ctx: DoorContext }"));
    assert!(text.contains("pub fn start(self) -> Busy"));
}
