//! Native encoding of the SDK's exact-base widget stream.
use super::{pair, validate};
use serde_json::{json, Value};
use std::ffi::c_char;
const PROFILE: &str = "org.ozma.widget-import/1";

fn indexed(records: &Value) -> Option<Value> {
    if records.is_null() {
        return Some(json!({}));
    }
    validate(records)?;
    let mut doc = records.clone();
    for path in [
        "/intent/extensions/org.ozma.widget-import~11/nodes",
        "/intent/content",
        "/intent/controls",
    ] {
        let rows = doc.pointer_mut(path)?;
        let mut order = vec![];
        let mut items = json!({});
        for row in rows.as_array()? {
            let id = row["id"].as_str()?;
            order.push(id.to_owned());
            items[id] = row.clone()
        }
        *rows = json!({"order":order,"items":items});
    }
    Some(doc)
}
fn diff(a: &Value, b: &Value, path: &mut Vec<String>, edits: &mut Vec<Value>) {
    if a == b {
        return;
    }
    if let (Some(left), Some(right)) = (a.as_object(), b.as_object()) {
        for (k, v) in left {
            path.push(k.clone());
            if let Some(other) = right.get(k) {
                diff(v, other, path, edits)
            } else {
                edits.push(json!({"path":path,"before":[v],"after":[]}))
            }
            path.pop();
        }
        for (k, v) in right {
            if !left.contains_key(k) {
                path.push(k.clone());
                edits.push(json!({"path":path,"before":[],"after":[v]}));
                path.pop();
            }
        }
    } else {
        edits.push(json!({"path":path,"before":[a],"after":[b]}));
    }
}
fn frame(old: &Value, new: &Value) -> Option<Value> {
    if new.is_null()
        || (!old.is_null() && old["application"]["app_id"] != new["application"]["app_id"])
    {
        return None;
    }
    let mut edits = vec![];
    diff(&indexed(old)?, &indexed(new)?, &mut vec![], &mut edits);
    if edits.len() > 2048 {
        return None;
    }
    Some(
        json!({"schema":"org.ozma.widget-stream/1","before":old["application"]["revision"],"after":new["application"]["revision"],"edits":edits}),
    )
}
fn apply(old: &Value, delta: &Value) -> Option<Value> {
    if delta["schema"] != "org.ozma.widget-stream/1"
        || delta.get("before")? != &old["application"]["revision"]
        || delta.as_object()?.len() != 4
    {
        return None;
    }
    let mut doc = indexed(old)?;
    let edits = delta["edits"].as_array()?;
    if edits.len() > 2048 {
        return None;
    }
    let mut paths = std::collections::BTreeSet::new();
    for e in edits {
        let path = e["path"].as_array()?;
        let before = e["before"].as_array()?;
        let after = e["after"].as_array()?;
        if !(1..=16).contains(&path.len())
            || before.len() > 1
            || after.len() > 1
            || before == after
            || e.as_object()?.len() != 3
        {
            return None;
        }
        let keys = path
            .iter()
            .map(|v| v.as_str().filter(|s| s.len() <= 256))
            .collect::<Option<Vec<_>>>()?;
        let (last, parents) = keys.split_last()?;
        let mut target = &mut doc;
        for k in parents {
            target = target.as_object_mut()?.get_mut(*k)?;
        }
        let map = target.as_object_mut()?;
        if map.get(*last) != before.first() {
            return None;
        }
        if let Some(value) = after.first() {
            map.insert(last.to_string(), value.clone());
        } else {
            map.remove(*last);
        }
        if !paths.insert(keys) {
            return None;
        }
    }
    let mut prev: Option<Vec<&str>> = None;
    for path in paths {
        if prev.as_ref().is_some_and(|p| path.starts_with(p)) {
            return None;
        }
        prev = Some(path)
    }
    let mut records = doc.clone();
    for key in ["nodes", "content", "controls"] {
        let rows = if key == "nodes" {
            records
                .get_mut("intent")?
                .get_mut("extensions")?
                .get_mut(PROFILE)?
                .get_mut(key)?
        } else {
            records.get_mut("intent")?.get_mut(key)?
        };
        if rows["order"].as_array()?.len() > 256
            || rows["order"].as_array()?.len() != rows["items"].as_object()?.len()
        {
            return None;
        }
        let mut list = vec![];
        let mut seen = std::collections::HashSet::new();
        for id in rows["order"].as_array()? {
            if !seen.insert(id.as_str()?) {
                return None;
            }
            list.push(rows["items"].get(id.as_str()?)?.clone())
        }
        *rows = Value::Array(list);
    }
    if indexed(&records)? != doc
        || records["application"]["revision"] != delta["after"]
        || (!old.is_null() && old["application"]["app_id"] != records["application"]["app_id"])
    {
        return None;
    }
    Some(records)
}
/// # Safety
/// Pass valid NUL-terminated JSON strings; use literal JSON null for an empty base.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_difference(
    old: *const c_char,
    new: *const c_char,
) -> *mut c_char {
    pair(old, new, frame)
}
/// # Safety
/// Pass valid NUL-terminated JSON strings. Release results with ozma_widget_free.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_apply(
    old: *const c_char,
    delta: *const c_char,
) -> *mut c_char {
    pair(old, delta, apply)
}
