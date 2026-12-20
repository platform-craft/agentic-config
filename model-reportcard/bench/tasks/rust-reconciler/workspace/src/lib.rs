//! Standard-library-only declarative reconciliation crate.

pub mod apply;
pub mod manifest;
pub mod planner;

pub use apply::{ApplyResult, StepOutcome};
pub use manifest::{diff, normalize, parse, Manifest, Resource};

/// One state transition produced by the planner.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Action {
    Create(Resource),
    Update(Resource),
    Delete(String),
}
