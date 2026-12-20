use std::collections::BTreeSet;

use reconciler::apply::apply;
use reconciler::planner::{plan, topo_order};
use reconciler::{normalize, parse, Action, Manifest, Resource, StepOutcome};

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

#[test]
fn parse_and_normalize_work() {
    let manifest = parse("resource db kind=Service tags=b,a ports=8080,80\n").expect("parse");
    let db = &manifest.resources["db"];
    assert_eq!(db.kind, "Service");
    assert_eq!(db.tags, vec!["b", "a"]);
    let canonical = normalize(db);
    assert_eq!(canonical.kind, "service");
    assert_eq!(canonical.tags, vec!["a", "b"]);
    assert_eq!(canonical.ports, vec![80, 8080]);
}

#[test]
fn topo_order_puts_dependencies_first() {
    let mut manifest = Manifest::new();
    manifest.insert(resource("app", &["cache"]));
    manifest.insert(resource("cache", &["db"]));
    manifest.insert(resource("db", &[]));
    assert_eq!(
        topo_order(&manifest).expect("topo"),
        vec!["db", "cache", "app"],
    );
}

#[test]
fn plan_creates_from_empty_state() {
    let mut desired = Manifest::new();
    desired.insert(resource("db", &[]));
    desired.insert(resource("app", &["db"]));
    let actions = plan(&desired, &Manifest::new()).expect("plan");
    assert_eq!(actions.len(), 2);
    assert!(matches!(actions[0], Action::Create(ref r) if r.id == "db"));
}

#[test]
fn apply_happy_path_records_every_resource() {
    let mut desired = Manifest::new();
    desired.insert(resource("db", &[]));
    let actions = plan(&desired, &Manifest::new()).expect("plan");
    let result = apply(&actions, &Manifest::new(), &BTreeSet::new());
    assert!(result.observed.resources.contains_key("db"));
    assert_eq!(
        result.outcome("db"),
        Some(&StepOutcome::Applied("db".to_string())),
    );
}
