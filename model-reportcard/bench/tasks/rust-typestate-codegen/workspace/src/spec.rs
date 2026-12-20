//! Declarative specification types consumed by the generator.

/// One value carried by the generated context.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Field {
    pub name: String,
    pub ty: String,
    pub default: Option<String>,
}

/// One state in the generated machine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct State {
    pub name: String,
    pub fields: Vec<Field>,
}

/// One named transition between two states.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Transition {
    pub from: String,
    pub to: String,
    pub method: String,
}

/// A complete machine specification.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StateMachine {
    pub name: String,
    pub states: Vec<State>,
    pub transitions: Vec<Transition>,
}
