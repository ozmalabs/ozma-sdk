//! Editable subset of widget_models. Qt5 JSON numbers must round-trip exactly.
use serde_json::Value;
use std::{
    collections::HashSet,
    ffi::{c_char, CStr, CString},
};

fn text(v: &Value) -> Option<&str> {
    let s = v.as_str()?;
    (!s.contains('\0') && s.chars().count() <= 4096).then_some(s)
}

fn tree<'a>(rows: &'a Value, depth: usize, ids: &mut HashSet<&'a str>) -> Option<()> {
    if depth > 24 {
        return None;
    }
    for n in rows.as_array()? {
        let id = text(&n["id"])?;
        if n.as_object()?.len() != 3 || id.is_empty() || !ids.insert(id) || ids.len() > 512 {
            return None;
        }
        text(&n["label"])?;
        tree(&n["children"], depth + 1, ids)?;
    }
    Some(())
}

fn normalize(mut model: Value) -> Option<Value> {
    if model["revision"].as_u64()? >= 1 << 53 {
        return None;
    }
    let fields = model.as_object()?.len();
    match model["type"].as_str()? {
        "table" if fields == 4 => {
            let cols = model["columns"].as_array()?;
            let rows = model["rows"].as_array()?;
            if !(1..=128).contains(&cols.len())
                || rows.len() > 512
                || cols.len() * (rows.len() + 1) > 2048
            {
                return None;
            }
            for col in cols {
                text(col)?;
            }
            for row in rows {
                let row = row.as_array()?;
                if row.len() != cols.len() {
                    return None;
                }
                for cell in row {
                    text(cell)?;
                }
            }
        }
        "tree" if fields == 3 => tree(&model["nodes"], 1, &mut HashSet::new())?,
        "document" if fields == 3 => {
            let paragraphs = model["paragraphs"].as_array_mut()?;
            if paragraphs.len() > 512 {
                return None;
            }
            let mut total = 0;
            for p in paragraphs {
                let runs = p.as_array_mut()?;
                total += runs.len();
                if runs.len() > 512 || total > 2048 {
                    return None;
                }
                for run in runs {
                    text(&run["text"])?;
                    let obj = run.as_object_mut()?;
                    for key in ["bold", "italic"] {
                        obj.entry(key).or_insert(Value::Bool(false)).as_bool()?;
                    }
                    if obj.len() != 3 {
                        return None;
                    }
                }
            }
        }
        _ => return None,
    }
    Some(model)
}

/// # Safety
/// Supply a live NUL-terminated JSON string. Release with ozma_widget_free.
#[no_mangle]
pub unsafe extern "C" fn ozma_widget_model(model: *const c_char) -> *mut c_char {
    if model.is_null() {
        return std::ptr::null_mut();
    }
    let raw = unsafe { CStr::from_ptr(model) }.to_bytes();
    if raw.len() > 4_194_304 {
        return std::ptr::null_mut();
    }
    serde_json::from_slice(raw)
        .ok()
        .and_then(normalize)
        .and_then(|v| CString::new(v.to_string()).ok())
        .map_or(std::ptr::null_mut(), CString::into_raw)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn canonical_runs_and_invalid_inputs() {
        let doc = json!({"type":"document","revision":1,"paragraphs":[[{"text":"α"}]]});
        assert_eq!(
            normalize(doc).unwrap()["paragraphs"][0][0],
            json!({"text":"α","bold":false,"italic":false})
        );
        let node = json!({"id":"x","label":"X","children":[]});
        for bad in [
            json!({"type":"tree","revision":1,"nodes":[node,node]}),
            json!({"type":"document","revision":1,"paragraphs":[[{"text":"a","bold":1}]]}),
            json!({"type":"table","revision":1,"columns":["A"],"rows":[[]]}),
            json!({"type":"tree","revision":9007199254740992u64,"nodes":[]}),
        ] {
            assert!(normalize(bad).is_none());
        }
    }
}
