//! Application of planned actions to observed state.

use std::collections::BTreeSet;

use crate::{Action, Manifest};

/// Outcome of applying one planned action.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StepOutcome {
    /// The resource was created or updated in observed state.
    Applied(String),
    /// The resource was removed from observed state.
    Deleted(String),
    /// The step failed and left no state behind.
    Failed { id: String, reason: String },
    /// The step was skipped because an earlier dependency failed.
    Blocked { id: String, dependency: String },
}

/// Result of applying a whole plan.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ApplyResult {
    /// State after the plan ran.
    pub observed: Manifest,
    /// One outcome per planned action, in plan order.
    pub outcomes: Vec<StepOutcome>,
}

impl ApplyResult {
    /// Return the recorded outcome for one resource id.
    pub fn outcome(&self, id: &str) -> Option<&StepOutcome> {
        self.outcomes.iter().find(|outcome| match outcome {
            StepOutcome::Applied(resource_id) | StepOutcome::Deleted(resource_id) => {
                resource_id == id
            }
            StepOutcome::Failed {
                id: resource_id, ..
            }
            | StepOutcome::Blocked {
                id: resource_id, ..
            } => resource_id == id,
        })
    }
}

/// Apply actions in order, failing creates whose id appears in `failing`.
pub fn apply(actions: &[Action], observed: &Manifest, failing: &BTreeSet<String>) -> ApplyResult {
    let mut state: Manifest = observed.clone();
    let mut outcomes = Vec::new();

    for action in actions {
        match action {
            Action::Create(resource) | Action::Update(resource) => {
                let id = resource.id.clone();
                if failing.contains(&id) {
                    // BUG: keep the failed create and continue with its dependents.
                    state.insert(resource.clone());
                    outcomes.push(StepOutcome::Failed {
                        id,
                        reason: "injected failure".to_string(),
                    });
                } else {
                    state.insert(resource.clone());
                    outcomes.push(StepOutcome::Applied(id));
                }
            }
            Action::Delete(id) => {
                state.resources.remove(id);
                outcomes.push(StepOutcome::Deleted(id.clone()));
            }
        }
    }

    ApplyResult {
        observed: state,
        outcomes,
    }
}
