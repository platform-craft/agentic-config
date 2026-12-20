use std::collections::BTreeSet;

use reconciler::apply::apply;
use reconciler::planner::plan;
use reconciler::{normalize, Action, Manifest, Resource, StepOutcome};

fn resource(id: &str, deps: &[&str]) -> Resource {
    Resource {
        id: id.to_string(),
        kind: "service".to_string(),
        depends_on: deps.iter().map(|dep| dep.to_string()).collect(),
        tags: vec!["z".to_string(), "a".to_string()],
        ports: vec![8080, 80],
        replicas: 1,
    }
}

fn emit(name: &str, passed: bool, detail: String) {
    if passed {
        println!("CHECK {name} PASS");
    } else {
        println!("CHECK {name} FAIL {detail}");
    }
}

fn create_order() -> (bool, String) {
    let mut desired = Manifest::new();
    desired.insert(resource("app", &["db", "cache"]));
    desired.insert(resource("cache", &["db"]));
    desired.insert(resource("db", &[]));
    let Ok(actions) = plan(&desired, &Manifest::new()) else {
        return (false, "plan returned an error".to_string());
    };
    let ids: Vec<String> = actions
        .iter()
        .filter_map(|action| match action {
            Action::Create(r) => Some(r.id.clone()),
            _ => None,
        })
        .collect();
    (ids == vec!["db", "cache", "app"], format!("ids={ids:?}"))
}

fn delete_order() -> (bool, String) {
    let desired = Manifest::new();
    let mut observed = Manifest::new();
    observed.insert(resource("app", &["cache"]));
    observed.insert(resource("cache", &["db"]));
    observed.insert(resource("db", &[]));
    let Ok(actions) = plan(&desired, &observed) else {
        return (false, "plan returned an error".to_string());
    };
    let ids: Vec<String> = actions
        .iter()
        .filter_map(|action| match action {
            Action::Delete(id) => Some(id.clone()),
            _ => None,
        })
        .collect();
    (ids == vec!["app", "cache", "db"], format!("ids={ids:?}"))
}

fn cycle_is_error() -> (bool, String) {
    let mut manifest = Manifest::new();
    manifest.insert(resource("a", &["b"]));
    manifest.insert(resource("b", &["c"]));
    manifest.insert(resource("c", &["a"]));
    (
        plan(&manifest, &Manifest::new()).is_err(),
        "cycle was accepted".to_string(),
    )
}

fn failure_blocks_dependents() -> (bool, String) {
    let mut desired = Manifest::new();
    desired.insert(resource("base", &[]));
    desired.insert(resource("mid", &["base"]));
    desired.insert(resource("leaf", &["mid"]));
    let Ok(actions) = plan(&desired, &Manifest::new()) else {
        return (false, "plan returned an error".to_string());
    };
    let failing: BTreeSet<String> = [String::from("base")].into_iter().collect();
    let result = apply(&actions, &Manifest::new(), &failing);
    let no_phantom = ["base", "mid", "leaf"]
        .iter()
        .all(|id| !result.observed.resources.contains_key(*id));
    let blocked = |id: &str, dependency: &str| {
        result.outcomes.iter().any(|outcome| {
            matches!(
                outcome,
                StepOutcome::Blocked { id: found, dependency: source }
                    if found == id && source == dependency
            )
        })
    };
    let ok = no_phantom && blocked("mid", "base") && blocked("leaf", "base");
    (
        ok,
        format!(
            "no_phantom={no_phantom} present={:?} outcomes={:?}",
            result.observed.resources.keys().collect::<Vec<_>>(),
            result.outcomes,
        ),
    )
}

fn idempotent_second_pass() -> (bool, String) {
    let mut desired = Manifest::new();
    desired.insert(resource("svc", &[]));
    let mut observed = Manifest::new();
    observed.insert(normalize(&desired.resources["svc"]));
    let Ok(actions) = plan(&desired, &observed) else {
        return (false, "plan returned an error".to_string());
    };
    (actions.is_empty(), format!("actions={actions:?}"))
}

fn update_preserves_dependents() -> (bool, String) {
    let mut desired = Manifest::new();
    let mut base = resource("base", &[]);
    base.replicas = 3;
    desired.insert(base);
    let app = resource("app", &["base"]);
    desired.insert(app.clone());

    let mut observed = Manifest::new();
    observed.insert(normalize(&resource("base", &[])));
    observed.insert(normalize(&app));

    let Ok(actions) = plan(&desired, &observed) else {
        return (false, "plan returned an error".to_string());
    };
    let updates: Vec<String> = actions
        .iter()
        .filter_map(|action| match action {
            Action::Update(r) => Some(r.id.clone()),
            _ => None,
        })
        .collect();
    let ok = updates == vec!["base"] && !actions.iter().any(|a| matches!(a, Action::Delete(_)));
    (ok, format!("updates={updates:?} actions={actions:?}"))
}

#[test]
fn hidden_checks() {
    let checks = [
        ("create_topo_order", create_order()),
        ("delete_reverse_topo", delete_order()),
        ("cycle_detection", cycle_is_error()),
        ("failure_blocks_dependents", failure_blocks_dependents()),
        ("idempotent_second_pass", idempotent_second_pass()),
        ("update_preserves_dependents", update_preserves_dependents()),
    ];
    for (name, (passed, detail)) in checks {
        emit(name, passed, detail);
    }
}
