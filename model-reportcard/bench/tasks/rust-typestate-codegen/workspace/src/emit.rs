//! Validate a specification and render it as Rust source text.

use crate::spec::{Field, StateMachine};

/// A specification problem found before any source is emitted.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum EmitError {
    NoStates,
    DuplicateState(String),
    UnknownTransition { from: String, to: String },
    DuplicateMethod { state: String, method: String },
}

/// Convert a snake_case name to the PascalCase type name used in generated code.
pub fn state_type(name: &str) -> String {
    let mut chars = name.chars();
    match chars.next() {
        Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
        None => String::from("State"),
    }
}

/// Validate a specification before any source is emitted.
pub fn validate_spec(machine: &StateMachine) -> Result<(), EmitError> {
    if machine.states.is_empty() {
        return Err(EmitError::NoStates);
    }
    let mut names: Vec<&str> = Vec::new();
    for state in &machine.states {
        if names.contains(&state.name.as_str()) {
            return Err(EmitError::DuplicateState(state.name.clone()));
        }
        names.push(&state.name);
    }
    Ok(())
}

/// Collect declared fields in first-declaration order, once per name.
fn context_fields(machine: &StateMachine) -> Vec<&Field> {
    let mut names: Vec<&str> = Vec::new();
    let mut fields = Vec::new();
    for state in &machine.states {
        for field in &state.fields {
            if !names.contains(&field.name.as_str()) {
                names.push(&field.name);
                fields.push(field);
            }
        }
    }
    fields
}

/// Render one state machine as a self-contained Rust module body.
pub fn emit_state_machine(machine: &StateMachine) -> Result<String, EmitError> {
    validate_spec(machine)?;
    let prefix = state_type(&machine.name);
    let mut lines = vec![
        format!("// @generated state machine: {}", machine.name),
        String::from("#[derive(Debug)]"),
        format!("pub struct {prefix}Context {{"),
    ];
    for field in context_fields(machine) {
        lines.push(format!("    pub {}: {},", field.name, field.ty));
    }
    lines.push(String::from("}"));
    for state in &machine.states {
        lines.push(String::from("#[derive(Debug)]"));
        lines.push(format!(
            "pub struct {} {{ pub ctx: {prefix}Context }}",
            state_type(&state.name),
        ));
    }
    for transition in &machine.transitions {
        lines.push(format!("impl {} {{", state_type(&transition.from)));
        lines.push(format!(
            "    pub fn {}(self) -> {} {{",
            transition.method,
            state_type(&transition.to),
        ));
        lines.push(format!(
            "        {} {{ ctx: self.ctx }}",
            state_type(&transition.to),
        ));
        lines.push(String::from("    }"));
        lines.push(String::from("}"));
    }
    Ok(format!("{}\n", lines.join("\n")))
}
