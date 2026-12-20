//! Dependency-aware planning of create, update, and delete actions.

use std::collections::{BTreeMap, BTreeSet};

use crate::{diff, Action, Manifest};

type Graph = BTreeMap<String, Vec<String>>;

fn graph(manifest: &Manifest) -> Graph {
    manifest
        .resources
        .iter()
        .map(|(id, resource)| (id.clone(), resource.depends_on.clone()))
        .collect()
}

fn visit(
    id: &str,
    graph: &Graph,
    visiting: &mut BTreeSet<String>,
    visited: &mut BTreeSet<String>,
    order: &mut Vec<String>,
) -> Result<(), String> {
    if visiting.contains(id) {
        return Err(format!("cycle at {id}"));
    }
    if visited.contains(id) {
        return Ok(());
    }
    visiting.insert(id.to_string());
    for dependency in graph.get(id).into_iter().flatten() {
        if !graph.contains_key(dependency) {
            return Err(format!("missing dependency: {dependency}"));
        }
        visit(dependency, graph, visiting, visited, order)?;
    }
    visiting.remove(id);
    visited.insert(id.to_string());
    order.push(id.to_string());
    Ok(())
}

/// Return resource ids with dependencies before their dependents.
pub fn topo_order(manifest: &Manifest) -> Result<Vec<String>, String> {
    let graph = graph(manifest);
    let mut visiting = BTreeSet::new();
    let mut visited = BTreeSet::new();
    let mut order = Vec::new();
    for id in graph.keys() {
        visit(id, &graph, &mut visiting, &mut visited, &mut order)?;
    }
    Ok(order)
}

fn action_id(action: &Action) -> &str {
    match action {
        Action::Create(resource) | Action::Update(resource) => &resource.id,
        Action::Delete(id) => id,
    }
}

fn position(order: &[String], id: &str) -> usize {
    order
        .iter()
        .position(|item| item == id)
        .unwrap_or(usize::MAX)
}

/// Plan a safe transition from observed state to the desired manifest.
pub fn plan(desired: &Manifest, observed: &Manifest) -> Result<Vec<Action>, String> {
    let desired_order = topo_order(desired)?;
    let observed_order = topo_order(observed)?;
    let mut creates = Vec::new();
    let mut updates = Vec::new();
    let mut deletes = Vec::new();
    for action in diff(desired, observed) {
        match action {
            Action::Create(_) => creates.push(action),
            Action::Update(_) => updates.push(action),
            Action::Delete(_) => deletes.push(action),
        }
    }
    creates.sort_by_key(|action| position(&desired_order, action_id(action)));
    // BUG: teardown walks the dependency graph forwards, so networks die first.
    deletes.sort_by_key(|action| position(&observed_order, action_id(action)));
    let mut result = deletes;
    result.extend(creates);
    result.extend(updates);
    Ok(result)
}
