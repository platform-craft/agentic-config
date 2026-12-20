use typestate_codegen::spec::{Field, State, StateMachine, Transition};
use typestate_codegen::{emit_state_machine, state_type, validate_spec};

fn emit(name: &str, passed: bool, detail: String) {
    if passed {
        println!("CHECK {name} PASS");
    } else {
        println!("CHECK {name} FAIL {detail}");
    }
}

fn machine() -> StateMachine {
    StateMachine {
        name: String::from("door"),
        states: vec![
            State {
                name: String::from("locked"),
                fields: vec![
                    Field {
                        name: String::from("code"),
                        ty: String::from("u32"),
                        default: Some(String::from("42")),
                    },
                    Field {
                        name: String::from("attempts"),
                        ty: String::from("u8"),
                        default: None,
                    },
                ],
            },
            State {
                name: String::from("open_door"),
                fields: Vec::new(),
            },
        ],
        transitions: vec![
            Transition {
                from: String::from("locked"),
                to: String::from("open_door"),
                method: String::from("unlock"),
            },
            Transition {
                from: String::from("open_door"),
                to: String::from("locked"),
                method: String::from("lock"),
            },
        ],
    }
}

fn pascal_case() -> (bool, String) {
    let got = state_type("open_door");
    (got == "OpenDoor", format!("got={got:?}"))
}

fn plain_name() -> (bool, String) {
    let got = state_type("locked");
    (got == "Locked", format!("got={got:?}"))
}

fn unknown_target_rejected() -> (bool, String) {
    let mut bad = machine();
    bad.transitions[0].to = String::from("missing");
    let result = validate_spec(&bad);
    (result.is_err(), format!("result={result:?}"))
}

fn valid_spec_accepted() -> (bool, String) {
    let result = validate_spec(&machine());
    (result.is_ok(), format!("result={result:?}"))
}

fn defaulted_fields_omitted() -> (bool, String) {
    let Ok(text) = emit_state_machine(&machine()) else {
        return (false, "emit returned an error".to_string());
    };
    let no_default = !text.contains("pub code: u32");
    let has_required = text.contains("pub attempts: u8");
    (
        no_default && has_required,
        format!("no_default={no_default} has_required={has_required} text={text:?}"),
    )
}

fn transitions_emitted() -> (bool, String) {
    let Ok(text) = emit_state_machine(&machine()) else {
        return (false, "emit returned an error".to_string());
    };
    let unlock = text.contains("pub fn unlock(self)");
    let lock = text.contains("pub fn lock(self)");
    let marker = text.contains("pub struct Locked { pub ctx: DoorContext }");
    (
        unlock && lock && marker,
        format!("unlock={unlock} lock={lock} marker={marker}"),
    )
}

#[test]
fn hidden_checks() {
    let checks = [
        ("pascal_case_state_names", pascal_case()),
        ("plain_state_name", plain_name()),
        ("unknown_target_rejected", unknown_target_rejected()),
        ("valid_spec_accepted", valid_spec_accepted()),
        ("defaulted_fields_omitted", defaulted_fields_omitted()),
        ("transitions_emitted", transitions_emitted()),
    ];
    for (name, (passed, detail)) in checks {
        emit(name, passed, detail);
    }
}
