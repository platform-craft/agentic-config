//! Parsing and comparison of declarative manifests.

use std::collections::BTreeMap;

use crate::Action;

/// One managed resource and its declared dependencies.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Resource {
    pub id: String,
    pub kind: String,
    pub depends_on: Vec<String>,
    pub tags: Vec<String>,
    pub ports: Vec<u16>,
    pub replicas: u32,
}

/// A named collection of resources.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Manifest {
    pub resources: BTreeMap<String, Resource>,
}

impl Manifest {
    /// Return an empty manifest.
    pub fn new() -> Self {
        Self::default()
    }

    /// Insert one resource under its own id.
    pub fn insert(&mut self, resource: Resource) {
        self.resources.insert(resource.id.clone(), resource);
    }
}

/// Return the canonical form a host read-back produces.
pub fn normalize(resource: &Resource) -> Resource {
    let mut canonical = resource.clone();
    canonical.tags.sort();
    canonical.tags.dedup();
    canonical.ports.sort_unstable();
    canonical.ports.dedup();
    canonical.depends_on.sort();
    canonical.kind = canonical.kind.to_lowercase();
    if canonical.replicas == 0 {
        canonical.replicas = 1;
    }
    canonical
}

fn split_list(text: &str) -> Vec<String> {
    text.split(',')
        .map(str::trim)
        .filter(|item| !item.is_empty())
        .map(String::from)
        .collect()
}

/// Parse the line-oriented manifest format with the standard library only.
pub fn parse(text: &str) -> Result<Manifest, String> {
    let mut manifest = Manifest::new();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let mut fields = trimmed.split_whitespace();
        let directive = fields.next().ok_or_else(|| "empty directive".to_string())?;
        if directive != "resource" {
            return Err(format!("unknown directive: {directive}"));
        }
        let id = fields
            .next()
            .ok_or_else(|| "missing resource id".to_string())?
            .to_string();
        let mut resource = Resource {
            id,
            kind: "service".to_string(),
            depends_on: Vec::new(),
            tags: Vec::new(),
            ports: Vec::new(),
            replicas: 1,
        };
        for field in fields {
            let (key, value) = field
                .split_once('=')
                .ok_or_else(|| format!("expected key=value, got {field}"))?;
            match key {
                "kind" => resource.kind = value.to_string(),
                "deps" => resource.depends_on = split_list(value),
                "tags" => resource.tags = split_list(value),
                "ports" => {
                    resource.ports = value
                        .split(',')
                        .filter(|port| !port.is_empty())
                        .map(|port| port.parse::<u16>().map_err(|error| error.to_string()))
                        .collect::<Result<Vec<u16>, String>>()?
                }
                "replicas" => {
                    resource.replicas = value.parse::<u32>().map_err(|error| error.to_string())?;
                }
                other => return Err(format!("unknown field: {other}")),
            }
        }
        manifest.insert(resource);
    }
    Ok(manifest)
}

fn equivalent(wanted: &Resource, current: &Resource) -> bool {
    // BUG: raw comparison treats reordered fields and written defaults as drift.
    wanted == current
}

/// Return the actions that move observed state toward the desired manifest.
pub fn diff(desired: &Manifest, observed: &Manifest) -> Vec<Action> {
    let mut actions = Vec::new();
    for id in desired.resources.keys() {
        let wanted = &desired.resources[id];
        match observed.resources.get(id) {
            None => actions.push(Action::Create(wanted.clone())),
            Some(current) if !equivalent(wanted, current) => {
                actions.push(Action::Update(wanted.clone()));
            }
            Some(_) => {}
        }
    }
    for id in observed.resources.keys() {
        if !desired.resources.contains_key(id) {
            actions.push(Action::Delete(id.clone()));
        }
    }
    actions
}
