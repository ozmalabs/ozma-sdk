//! Toolkit-neutral, read-only widget inventory compiler. No Python runtime required.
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
        let reason = match role {
            "window" | "group" | "label" => None,
            "button" | "toggle" | "text-input" => Some("unbound"),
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
    let expected = compile(records["application"]["app_id"].as_str()?, nodes)?;
    if &expected != records {
        return None;
    }
    Some(nodes.to_string())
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
