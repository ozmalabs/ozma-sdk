//! Toolkit-neutral widget inventory and explicit task bindings.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    ffi::{c_char, CStr, CString},
    fmt::Write,
};

fn valid(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 96
        && id.as_bytes()[0].is_ascii_alphanumeric()
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}

pub fn compile(id: &str, nodes: &Value) -> Option<Value> {
    bind(id, nodes, &json!({}))
}

fn bind(id: &str, nodes: &Value, bindings: &Value) -> Option<Value> {
    let mut pending = bindings.as_object()?.clone();
    let mut enabled = HashMap::new();
    let mut tasks = json!({"inspect":{"contract":"org.ozma.widget-import","revision":"1","operation":"inspect","permissions":[],"confirmation":false}});
    let mut actions = vec![
        json!({"id":"inspect","application_task":"inspect","phase":"view","mode":"read","role":"primary"}),
    ];
    let mut controls = Vec::new();
    let list = nodes.as_array()?;
    if !valid(id) || !(1..=256).contains(&list.len()) {
        return None;
    }
    let mut parents = HashMap::new();
    let mut content = Vec::new();
    let mut diagnostics = Vec::new();
    for (i, n) in list.iter().enumerate() {
        let key = n["id"].as_str()?;
        let role = n["role"].as_str()?;
        if n.as_object()?.len() != 6
            || !valid(key)
            || parents.contains_key(key)
            || n["label"].as_str()?.chars().count() > 1024
            || n["label"].as_str()?.contains('\0')
            || !n["visible"].is_boolean()
            || (i != 0 && role == "window")
            || !n["enabled"].is_boolean()
        {
            return None;
        }
        let (depth, visible, links) = if i == 0 && n.get("parent")?.is_null() {
            (1, true, json!([]))
        } else {
            let p = n["parent"].as_str()?;
            let &(depth, visible, parent_role) = parents.get(p)?;
            if !matches!(parent_role, "group" | "window") {
                return None;
            }
            (depth + 1, visible, json!([p]))
        };
        if depth > 32 {
            return None;
        }
        let visible = visible && n["visible"].as_bool()?;
        parents.insert(key, (depth, visible, role));
        let active = visible
            && n["enabled"].as_bool()?
            && n["parent"]
                .as_str()
                .is_none_or(|p| enabled.get(p) == Some(&true));
        enabled.insert(key, active);
        let mut bound = false;
        if let Some(spec) = pending.remove(key) {
            let activation = match role {
                "button" => "discrete",
                "toggle" => "latching",
                "text-input" => "absolute",
                _ => return None,
            };
            let perms = spec["permissions"].as_array()?;
            if spec.as_object()?.len() != 5
                || !spec["confirmation"].is_boolean()
                || ["contract", "revision", "operation"]
                    .iter()
                    .any(|k| !spec[*k].as_str().is_some_and(valid))
                || perms.len() > 32
                || perms
                    .iter()
                    .enumerate()
                    .any(|(i, p)| !p.as_str().is_some_and(valid) || perms[..i].contains(p))
            {
                return None;
            }
            if active {
                let target = format!("invoke.{key}");
                tasks[&target] = spec;
                actions.push(json!({"id":target,"application_task":target,"phase":"editing","mode":"edit","role":"primary"}));
                let args = if role == "button" {
                    json!([])
                } else {
                    json!([{"name":"value","type":if role=="toggle"{"boolean"}else{"string"}}])
                };
                controls.push(json!({"id":key,"target":target,"activation":activation,"arguments":args,"cadence":"one-shot","feedback":{"source":"service","kind":"confirmed"}}));
                bound = true;
            }
        }
        let reason = match role {
            "window" | "group" | "label" => None,
            "button" | "toggle" | "text-input" => (!bound).then_some("unbound"),
            "unsupported" => Some("unsupported"),
            "text-area" | "choice" | "range" | "list" | "tree" | "table" | "menu" | "progress" => {
                Some("structure-only")
            }
            _ => return None,
        };
        if let Some(reason) = reason {
            diagnostics.push(json!({"id":key,"reason":reason}))
        }
        content.push(json!({"id":key,"entity":{"type":"widget","scope":id,"id":key},"role":role,"relationships":links,"visibility":[if visible{"visible"}else{"silence"}],"attention":{"audience":"principal","urgency":"supporting"}}));
    }
    let mut app = json!({"schema":"org.ozma.application/1","app_id":id,"state":{},"tasks":{"inspect":{"contract":"org.ozma.widget-import","revision":"1","operation":"inspect","permissions":[],"confirmation":false}}});
    let mut intent = json!({"schema":"org.ozma.interface-intent/1","profile_revision":"draft-1","document_id":id,"predicate_vocabulary":"org.ozma.interface-predicate/1","content":content,"controls":[],"tasks":[{"id":"inspect","application_task":"inspect","phase":"view","mode":"read","role":"primary"}],"groups":[],"rules":[],"extensions":{"org.ozma.widget-import/1":{"nodes":nodes,"diagnostics":diagnostics}}});
    if !pending.is_empty() {
        return None;
    }
    app["tasks"] = tasks;
    intent["controls"] = json!(controls);
    intent["tasks"] = json!(actions);
    let mut material = json!([app, intent]);
    material.sort_all_objects();
    let mut raw = String::new();
    for u in material.to_string().encode_utf16() {
        if u < 127 {
            raw.push(u as u8 as char)
        } else {
            write!(raw, "\\u{u:04x}").ok()?
        }
    }
    let revision = format!("{:x}", Sha256::digest(raw));
    app["revision"] = json!(revision);
    intent["revision"] = json!(revision);
    intent["application"] = json!({"id":id,"revision":revision});
    Some(json!({"application":app,"intent":intent}))
}

fn validate(records: &Value) -> Option<String> {
    let nodes = &records["intent"]["extensions"]["org.ozma.widget-import/1"]["nodes"];
    let mut bindings = json!({});
    for (key, spec) in records["application"]["tasks"].as_object()? {
        if let Some(k) = key.strip_prefix("invoke.") {
            bindings[k] = spec.clone()
        }
    }
    let expected = bind(records["application"]["app_id"].as_str()?, nodes, &bindings)?;
    if &expected != records {
        return None;
    }
    Some(nodes.to_string())
}
mod model;
mod stream;
fn pair(
    first: *const c_char,
    second: *const c_char,
    run: fn(&Value, &Value) -> Option<Value>,
) -> *mut c_char {
    if first.is_null() || second.is_null() {
        return std::ptr::null_mut();
    }
    let read = || {
        let parse = |p| {
            let raw = unsafe { CStr::from_ptr(p) }.to_bytes();
            if raw.len() > 4_194_304 {
                return None;
            }
            serde_json::from_slice::<Value>(raw).ok()
        };
        let result = run(&parse(first)?, &parse(second)?)?;
        let out = result.to_string();
        if out.len() > 4_194_304 {
            return None;
        }
        Some(CString::new(out).ok()?.into_raw())
    };
    std::panic::catch_unwind(read)
        .ok()
        .flatten()
        .unwrap_or(std::ptr::null_mut())
}
/// # Safety
/// Pass two valid NUL-terminated JSON strings. Free the result with ozma_widget_free.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_bind(
    records: *const c_char,
    policy: *const c_char,
) -> *mut c_char {
    pair(records, policy, |r, p| {
        validate(r)?;
        bind(
            r["application"]["app_id"].as_str()?,
            &r["intent"]["extensions"]["org.ozma.widget-import/1"]["nodes"],
            p,
        )
    })
}
/// # Safety
/// Both inputs must be valid NUL-terminated JSON. The owner authorizes the returned proposal.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_propose(
    records: *const c_char,
    event: *const c_char,
) -> *mut c_char {
    pair(records, event, |r, e| {
        validate(r)?;
        let app = &r["application"];
        let key = e["id"].as_str()?;
        let target = format!("invoke.{key}");
        let task = &app["tasks"][&target];
        if e.as_object()?.len() != 4 || e["revision"] != app["revision"] || task.is_null() {
            return None;
        }
        let control = r["intent"]["controls"]
            .as_array()?
            .iter()
            .find(|c| c["id"] == key)?;
        let v = e.get("value")?;
        match (control["activation"].as_str()?, e["event"].as_str()?) {
            ("discrete", "activate") if v == "" => {}
            ("latching", "toggle") if v == "true" || v == "false" => {}
            ("absolute", "submit") if v.as_str()?.len() <= 65536 => {}
            _ => return None,
        }
        Some(
            json!({"app":app["app_id"],"revision":app["revision"],"target":target,"task":task,"value":match e["event"].as_str()?{"activate"=>Value::Null,"toggle"=>json!(v=="true"),_=>v.clone()}}),
        )
    })
}
/// # Safety
/// Inputs must remain valid NUL-terminated strings. The callback must not unwind
/// and may only borrow the proposal during the call. The owner must validate
/// revision, permissions and confirmation in its own effect transaction.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_dispatch(
    records: *const c_char,
    event: *const c_char,
    owner: Option<unsafe extern "C" fn(*const c_char, *mut std::ffi::c_void) -> i32>,
    data: *mut std::ffi::c_void,
) -> i32 {
    let Some(owner) = owner else { return 0 };
    let proposal = ozma_widget_propose(records, event);
    if proposal.is_null() {
        return 0;
    }
    let result = owner(proposal, data);
    ozma_widget_free(proposal);
    i32::from(result == 1)
}

/// # Safety
/// Input must be a live NUL-terminated JSON string. Free output with ozma_widget_free.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_validate(records: *const c_char) -> *mut c_char {
    if records.is_null() {
        return std::ptr::null_mut();
    }
    let read = || {
        let raw = CStr::from_ptr(records).to_bytes();
        if raw.len() > 4_194_304 {
            return None;
        }
        let value: Value = serde_json::from_slice(raw).ok()?;
        Some(CString::new(validate(&value)?).ok()?.into_raw())
    };
    std::panic::catch_unwind(read)
        .ok()
        .flatten()
        .unwrap_or(std::ptr::null_mut())
}

/// # Safety
/// Both pointers must be valid NUL-terminated strings for the call duration.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_compile(
    app: *const c_char,
    nodes: *const c_char,
) -> *mut c_char {
    if app.is_null() || nodes.is_null() {
        return std::ptr::null_mut();
    }
    let run = || {
        let raw = CStr::from_ptr(nodes).to_bytes();
        if raw.len() > 2_000_000 {
            return None;
        }
        let records = compile(
            CStr::from_ptr(app).to_str().ok()?,
            &serde_json::from_slice(raw).ok()?,
        )?;
        Some(CString::new(records.to_string()).ok()?.into_raw())
    };
    std::panic::catch_unwind(run)
        .ok()
        .flatten()
        .unwrap_or(std::ptr::null_mut())
}
/// # Safety
/// Pass null or a live result from ozma_widget_compile exactly once.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_free(value: *mut c_char) {
    if !value.is_null() {
        drop(CString::from_raw(value))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn validate_whole_record() {
        let nodes = json!([{"id":"save","parent":null,"label":"Save","role":"button","visible":true,"enabled":true}]);
        let mut doc = compile("app", &nodes).unwrap();
        assert_eq!(validate(&doc), Some(nodes.to_string()));
        doc["application"]["tasks"]["inspect"]["operation"] = json!("execute");
        assert!(validate(&doc).is_none());
    }
    #[test]
    fn leaf_cannot_have_children() {
        let nodes = json!([{"id":"save","parent":null,"label":"Save","role":"button","visible":true,"enabled":true},{"id":"extra","parent":"save","label":"Extra","role":"button","visible":true,"enabled":true}]);
        assert!(compile("app", &nodes).is_none());
    }
}
