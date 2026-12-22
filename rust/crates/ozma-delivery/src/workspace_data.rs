//! Derive approved count sources and schema features from the pinned package.
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    path::Path,
};
const CONTRACT: &str = include_str!("../../../../python/ozma_sdk/contracts/workspace-data-v1.json");
fn identifier(id: &str) -> bool {
    !id.is_empty()
        && id.as_bytes()[0].is_ascii_alphanumeric()
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}
pub(super) fn profile(stage: &Path, pin: &str, app: &str) -> Result<Value, String> {
    if !identifier(app) {
        return Err("invalid workspace id".into());
    }
    let key = format!("app:{app}");
    let (parent, hash) = crate::pack::manifest_digest(stage, pin, &key)?;
    crate::workspace_intent::verify(&parent)?;
    let c = &parent["composition"];
    let contract: Value =
        serde_json::from_str(CONTRACT).map_err(|_| "invalid compiled contract")?;
    if parent["id"] != app
        || c["dataContract"] != contract["schema"]
        || c.as_object().is_none_or(|o| {
            o.keys().any(|k| {
                !matches!(
                    k.as_str(),
                    "schema"
                        | "selection"
                        | "members"
                        | "dataContract"
                        | "dataRevision"
                        | "bindings"
                        | "countPolicy"
                        | "refreshMs"
                        | "notifyOnSave"
                        | "watchReadings"
                )
            })
        })
    {
        return Err("unsupported data composition".into());
    }
    let mut resources = serde_json::Map::new();
    resources.insert(key, json!(hash));
    let mut members = HashMap::new();
    for m in c["members"]
        .as_array()
        .filter(|a| (2..=12).contains(&a.len()))
        .ok_or("invalid members")?
    {
        let id = m["id"].as_str().ok_or("missing member")?;
        let key = format!("surface:{app}:{id}");
        let (child, digest) = crate::pack::manifest_digest(stage, pin, &key)?;
        if m.as_object().is_none_or(|o| o.len() != 3)
            || members
                .insert(id, (child["surface"].clone(), &m["target"]))
                .is_some()
        {
            return Err("invalid member".into());
        }
        resources.insert(key, json!(digest));
    }
    let policy = &c["countPolicy"];
    let providers = policy["providers"].as_array().ok_or("missing policy")?;
    if policy.as_object().is_none_or(|o| o.len() != 3)
        || policy["freshness"] != "current"
        || !policy["maxCollectionBytes"]
            .as_u64()
            .is_some_and(|n| n <= 1048576)
        || !(1..=3).contains(&providers.len())
        || providers.iter().enumerate().any(|(i, p)| {
            providers[..i].contains(p)
                || !matches!(p.as_str(), Some("summary" | "collection" | "worker"))
        })
    {
        return Err("unsupported count policy".into());
    }
    let summary = providers.iter().any(|p| p == "summary");
    let worker = providers.iter().any(|p| p == "worker");
    let mut ids = HashSet::new();
    let mut rows = vec![];
    let mut has_count = false;
    for b in c["bindings"].as_array().ok_or("missing bindings")? {
        let id = b["id"].as_str().ok_or("missing binding")?;
        let source = b["source"].as_str().ok_or("invalid source")?;
        let (role, target) = members.get(source).ok_or("unknown source")?;
        if !identifier(id)
            || id.len() > 40
            || !ids.insert(id)
            || !b["label"]
                .as_str()
                .is_some_and(|s| (1..=80).contains(&s.chars().count()))
            || b["access"] != "read"
        {
            return Err("invalid read binding".into());
        }
        let mut seen = HashSet::new();
        for t in b["targets"]
            .as_array()
            .filter(|a| !a.is_empty() && a.len() < members.len())
            .ok_or("invalid targets")?
        {
            let name = t.as_str().ok_or("invalid target")?;
            if name == source || !members.contains_key(name) || !seen.insert(name) {
                return Err("invalid target".into());
            }
        }
        let fields = b.as_object().ok_or("invalid binding")?.len();
        match b["type"].as_str() {
            Some("integer") if fields == 7 => {
                let measure = b["measure"].as_str().ok_or("missing measure")?;
                let spec = &contract["providers"][measure];
                if spec["type"] != "integer"
                    || !spec["roles"].as_array().is_some_and(|r| r.contains(role))
                {
                    return Err("unsupported count".into());
                }
                has_count = true;
                let row = json!([target, null, measure, c["dataRevision"]]);
                if summary && !rows.contains(&row) {
                    rows.push(row)
                }
            }
            Some("literal-text")
                if fields == 9
                    && role == "spreadsheet"
                    && b["document"] == "primary"
                    && b["row"].as_u64().is_some_and(|v| (1..=500).contains(&v))
                    && b["column"].as_u64().is_some_and(|v| (1..=100).contains(&v)) => {}
            _ => return Err("unsupported workspace binding".into()),
        }
    }
    if !has_count {
        return Err("integer count required".into());
    }
    let catalog: Vec<(String, String)> =
        serde_json::from_str(include_str!("workspace-schema.json"))
            .map_err(|_| "invalid catalog")?;
    let ddl: Vec<_> = catalog
        .into_iter()
        .filter(|(name, _)| {
            name.starts_with("trigger:revoke_workspace_")
                || (summary
                    && matches!(name.as_str(), "table:count_sources" | "table:count_summary"))
                || (worker && name == "table:count_worker")
        })
        .map(|(_, sql)| sql)
        .collect();
    if ddl.len() != 4 + 2 * usize::from(summary) + usize::from(worker) {
        return Err("missing data schema".into());
    }
    Ok(json!({"resources":resources,"policy":[],"summaries":rows,"ddl":ddl}))
}
