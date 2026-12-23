//! Reconstruct both records from the manifest and compiled document vocabulary.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fmt::Write, sync::OnceLock};
const SAVE: &str = "org.ozma.document-save/1";
const CELL: &str = "org.ozma.workspace-cell/1";
fn templates() -> &'static Value {
    static DATA: OnceLock<Value> = OnceLock::new();
    DATA.get_or_init(|| {
        serde_json::from_str(include_str!("workspace-intent.json")).expect("compiled vocabulary")
    })
}
// Python's compact sorted JSON uses ASCII escapes, including UTF-16 surrogate pairs.
fn digest(v: &Value) -> String {
    let mut sorted = v.clone();
    sorted.sort_all_objects();
    let mut out = String::new();
    for unit in sorted.to_string().encode_utf16() {
        if unit < 127 {
            out.push(unit as u8 as char)
        } else {
            write!(out, "\\u{unit:04x}").unwrap()
        }
    }
    format!("{:x}", Sha256::digest(out))
}
fn valid_save(s: &Value) -> bool {
    let default = &templates()["save"];
    let Some(o) = s.as_object() else { return false };
    if o.len() != default.as_object().unwrap().len() || o.keys().any(|k| default.get(k).is_none()) {
        return false;
    }
    for k in ["task", "control", "conflict", "completion"] {
        if s[k] != default[k] {
            return false;
        }
    }
    for (key, required) in [("flushOn", "leave"), ("retryOn", "explicit")] {
        let Some(events) = s[key].as_array() else {
            return false;
        };
        let allowed = default[key].as_array().unwrap();
        if events.len() > allowed.len()
            || !events.iter().any(|e| e == required)
            || events
                .iter()
                .enumerate()
                .any(|(i, e)| !allowed.contains(e) || events[..i].contains(e))
        {
            return false;
        }
    }
    let (Some(idle), Some(max)) = (
        s["trigger"]["afterIdleMs"].as_u64(),
        s["trigger"]["maxWaitMs"].as_u64(),
    ) else {
        return false;
    };
    let recovery = &s["recovery"];
    s["trigger"].as_object().is_some_and(|o| o.len() == 2)
        && 100 <= idle
        && idle <= max
        && max <= 60000
        && (recovery.is_null()
            || (recovery.as_object().is_some_and(|o| o.len() == 2)
                && recovery["storage"] == "device-opt-in"
                && recovery["afterIdleMs"]
                    .as_u64()
                    .is_some_and(|n| (50..=idle).contains(&n))))
}
fn parent(app: &Value) -> Result<Value, String> {
    let c = &app["composition"];
    if c["schema"] != "org.ozma.workspace/1" || c["selection"] != "local-exclusive" {
        return Err("invalid composition".into());
    }
    for m in c["members"].as_array().ok_or("missing members")? {
        let id = m["id"].as_str().ok_or("missing member id")?;
        if id.is_empty()
            || id.len() > 40
            || !id.as_bytes()[0].is_ascii_alphanumeric()
            || !id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
            || m["target"] != format!("surface-{}", digest(&json!([app["id"], id])))
        {
            return Err("invalid member identity".into());
        }
    }
    let mut expected = templates()["parent"].clone();
    if (c.get("dataContract").is_some() || c.get("dataRevision").is_some())
        && (c["dataContract"] != "org.ozma.data.workspace/1"
            || c["dataRevision"] != templates()["dataRevision"]
            || c.get("bindings").is_none())
    {
        return Err("invalid data contract".into());
    }
    if let Some(bindings) = c.get("bindings") {
        if !bindings
            .as_array()
            .is_some_and(|b| (1..=16).contains(&b.len()) && b.iter().all(|v| v["access"] == "read"))
        {
            return Err("invalid workspace bindings".into());
        }
        let mut view =
            json!({"when":"open","access":"read","storage":"transient","missing":"unavailable"});
        if let Some(ms) = c.get("refreshMs") {
            if !ms.as_u64().is_some_and(|n| (5000..=300000).contains(&n)) {
                return Err("invalid refresh".into());
            }
            view["when"] = json!("visible");
            view["intervalMs"] = ms.clone();
            view["onFailure"] = json!("clear");
        }
        expected["intent"]["extensions"][CELL] = view;
    } else if c.get("refreshMs").is_some() {
        return Err("missing bindings".into());
    }
    for (key, mode) in [
        ("notifyOnSave", "same-origin"),
        ("watchReadings", "prefer-owner"),
    ] {
        if let Some(value) = c.get(key) {
            if value != mode || c.get("refreshMs").is_none() {
                return Err("unsupported notification".into());
            }
            expected["intent"]["extensions"][CELL][key] = value.clone()
        }
    }
    Ok(expected)
}
pub fn verify(app: &Value) -> Result<(), String> {
    let mut base = app.clone();
    let fields = base.as_object_mut().ok_or("invalid manifest")?;
    fields.remove("application");
    fields.remove("intent");
    if fields.len() != 6
        || !app["id"].is_string()
        || !app["title"].is_string()
        || app["files"] != json!([])
        || app["widgets"] != json!([])
    {
        return Err("invalid workspace manifest".into());
    }
    let mut expected = match app["kind"].as_str() {
        Some("workspace") => parent(app)?,
        Some("document") => {
            let surface = app["surface"].as_str().ok_or("missing surface")?;
            let vocabulary = match app["intent"]["extensions"]["org.ozma.document-operations/1"]
                ["edition"]
                .as_u64()
            {
                Some(5) => "documents",
                Some(3 | 4) => "fourthDocuments",
                Some(2) => "secondDocuments",
                _ => "previousDocuments",
            };
            let mut doc = if matches!(surface, "rich-text" | "vector-canvas")
                && app["intent"]["extensions"]["org.ozma.document-operations/1"]["edition"] == 3
            {
                templates()[if surface == "rich-text" {
                    "thirdWriter"
                } else {
                    "thirdCanvas"
                }]
                .clone()
            } else {
                templates()[vocabulary]
                    .get(surface)
                    .ok_or("unsupported surface")?
                    .clone()
            };
            let save = &app["intent"]["extensions"][SAVE];
            if !valid_save(save) {
                return Err("invalid save intent".into());
            }
            doc["intent"]["extensions"][SAVE] = save.clone();
            base = json!({"manifest":base,"commands":templates()["commands"][surface],"workspace":"org.ozma.document-workspace/1","save":save});
            let operations = "org.ozma.document-operations/1";
            if app["intent"]["extensions"].get(operations).is_some() {
                base["operations"] = doc["intent"]["extensions"][operations].clone();
            } else {
                // Reconstruct the original vocabulary for previously pinned packages.
                doc["intent"]["extensions"]
                    .as_object_mut()
                    .unwrap()
                    .remove(operations);
                doc["application"]["tasks"]
                    .as_object_mut()
                    .unwrap()
                    .retain(|k, _| !k.starts_with("surface."));
                for (list, key) in [("tasks", "id"), ("controls", "target")] {
                    doc["intent"][list]
                        .as_array_mut()
                        .unwrap()
                        .retain(|v| !v[key].as_str().is_some_and(|s| s.starts_with("surface.")));
                }
            }
            doc
        }
        _ => return Err("invalid surface".into()),
    };
    let revision = json!(digest(&base));
    let id = &app["id"];
    expected["application"]["app_id"] = id.clone();
    expected["application"]["revision"] = revision.clone();
    expected["intent"]["revision"] = revision.clone();
    expected["intent"]["application"] = json!({"id":id,"revision":revision});
    expected["intent"]["content"][0]["entity"]["id"] = id.clone();
    if expected["application"] != app["application"] || expected["intent"] != app["intent"] {
        return Err("invalid application or interface intent".into());
    }
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn save_obligations() {
        let mut s = templates()["save"].clone();
        assert!(valid_save(&s));
        s["recovery"]["storage"] = json!("remote");
        assert!(!valid_save(&s));
        s["recovery"] = Value::Null;
        assert!(valid_save(&s));
        s["trigger"]["extra"] = json!(true);
        assert!(!valid_save(&s));
    }
}
