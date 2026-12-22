use rusqlite::{params, Connection, OpenFlags};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, path::Path};

const SCHEMA: &str = "org.ozma.provider-evidence/1";
const MAX: usize = 1024;

fn canonical(v: &Value) -> Result<String, String> {
    match v {
        Value::Object(m) => {
            let mut entries: Vec<_> = m.iter().collect();
            entries.sort_by(|a, b| a.0.cmp(b.0));
            Ok(format!(
                "{{{}}}",
                entries
                    .into_iter()
                    .map(|(k, v)| Ok(format!(
                        "{}:{}",
                        serde_json::to_string(k).map_err(|e| e.to_string())?,
                        canonical(v)?
                    )))
                    .collect::<Result<Vec<_>, String>>()?
                    .join(",")
            ))
        }
        Value::Array(a) => Ok(format!(
            "[{}]",
            a.iter()
                .map(canonical)
                .collect::<Result<Vec<_>, _>>()?
                .join(",")
        )),
        _ => serde_json::to_string(v).map_err(|e| e.to_string()),
    }
}
fn hash(v: &Value) -> Result<String, String> {
    Ok(format!("{:x}", Sha256::digest(canonical(v)?.as_bytes())))
}
fn obj(entries: impl IntoIterator<Item = (String, Value)>) -> Value {
    Value::Object(entries.into_iter().collect())
}
fn records_value(r: &BTreeMap<String, (String, String)>) -> Value {
    obj(r.iter().map(|(id, (d, receipt))| {
        (
            id.clone(),
            Value::Array(vec![
                Value::String(d.clone()),
                Value::String(receipt.clone()),
            ]),
        )
    }))
}
fn meta_value(m: &BTreeMap<String, String>) -> Value {
    obj(m.iter().map(|(k, v)| (k.clone(), Value::String(v.clone()))))
}
type Snapshot = (BTreeMap<String, String>, BTreeMap<String, (String, String)>);
fn snapshot(path: &Path) -> Result<Snapshot, String> {
    crate::provider_replica::private(path, false)?;
    let db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    db.execute_batch("BEGIN").map_err(|e| e.to_string())?;
    let meta: BTreeMap<String, String> = db
        .prepare("SELECT key,value FROM replica_metadata")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    let cap = meta
        .get("remote_capacity")
        .and_then(|s| s.parse::<usize>().ok());
    if meta.len() != 2
        || !meta.contains_key("installation")
        || !meta["installation"]
            .chars()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
        || meta["installation"].len() != 64
        || !cap.is_some_and(|n| (1..=MAX).contains(&n))
    {
        return Err("invalid provider metadata".into());
    }
    let rows: Vec<(String, String, String)> = db
        .prepare("SELECT id,descriptor,receipt FROM replica_requests ORDER BY id LIMIT 1025")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if rows.len() > cap.unwrap() {
        return Err("ledger exceeds capacity".into());
    }
    let mut out = BTreeMap::new();
    for (id, d, r) in rows {
        crate::provider_replica::validate(&id, &d, &r)?;
        out.insert(id, (d, r));
    }
    Ok((meta, out))
}

pub fn export(replica: &Path, base: Option<&Path>) -> Result<Value, String> {
    let (meta, after) = snapshot(replica)?;
    let before = if let Some(p) = base {
        let (bm, br) = snapshot(p)?;
        if bm != meta {
            return Err("different provider installation".into());
        }
        if br.iter().any(|(k, v)| after.get(k) != Some(v)) {
            return Err("replica is not an append-only extension".into());
        }
        br
    } else {
        BTreeMap::new()
    };
    let mut edits = Vec::new();
    for (id, (d, r)) in &after {
        if !before.contains_key(id) {
            edits.push(serde_json::json!({"path":[id],"before":[],"after":[[d,r]]}));
        }
    }
    Ok(
        serde_json::json!({"schema":SCHEMA,"metadata":meta_value(&meta),"before":hash(&records_value(&before))?,"after":hash(&records_value(&after))?,"edits":edits}),
    )
}

pub fn apply(evidence: &Value, dest: &Path) -> Result<String, String> {
    let invalid = || "invalid provider evidence".to_string();
    let e = evidence.as_object().ok_or_else(invalid)?;
    if e.len() != 5
        || !["schema", "metadata", "before", "after", "edits"]
            .iter()
            .all(|k| e.contains_key(*k))
        || e["schema"] != SCHEMA
    {
        return Err(invalid());
    }
    let meta = e["metadata"]
        .as_object()
        .ok_or_else(|| "invalid provider evidence records".to_string())?;
    let cap = meta
        .get("remote_capacity")
        .and_then(Value::as_str)
        .and_then(|s| s.parse::<usize>().ok());
    if meta.len() != 2
        || !meta
            .get("installation")
            .and_then(Value::as_str)
            .is_some_and(|s| {
                s.len() == 64
                    && s.bytes()
                        .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            })
        || !cap.is_some_and(|n| (1..=MAX).contains(&n))
    {
        return Err("invalid provider evidence records".into());
    }
    let edits = e["edits"]
        .as_array()
        .ok_or_else(|| "invalid provider evidence records".to_string())?;
    if edits.len() > MAX {
        return Err("invalid provider evidence records".into());
    }
    let mut incoming = BTreeMap::new();
    for edit in edits {
        let x = edit.as_object().ok_or_else(invalid)?;
        if x.len() != 3
            || !["path", "before", "after"]
                .iter()
                .all(|k| x.contains_key(*k))
            || x["before"] != Value::Array(vec![])
        {
            return Err(invalid());
        }
        let p = x["path"]
            .as_array()
            .filter(|p| p.len() == 1)
            .ok_or_else(invalid)?;
        let id = p[0].as_str().ok_or_else(invalid)?;
        let a = x["after"]
            .as_array()
            .filter(|a| a.len() == 1)
            .ok_or_else(invalid)?;
        let pair = a[0]
            .as_array()
            .filter(|a| a.len() == 2)
            .ok_or_else(invalid)?;
        let d = pair[0].as_str().ok_or_else(invalid)?.to_string();
        let r = pair[1].as_str().ok_or_else(invalid)?.to_string();
        crate::provider_replica::validate(id, &d, &r)?;
        if incoming.insert(id.to_string(), (d, r)).is_some() {
            return Err("invalid edit".into());
        }
    }
    let meta: BTreeMap<String, String> = meta
        .iter()
        .map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string()))
        .collect();
    crate::provider_replica::private(dest, true)?;
    let mut db = Connection::open_with_flags(
        dest,
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    let tables: std::collections::BTreeSet<String> = tx
        .prepare("SELECT name FROM sqlite_master WHERE type='table'")
        .map_err(|e| e.to_string())?
        .query_map([], |r| r.get(0))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if !tables.is_empty()
        && tables
            != [
                "replica_metadata".to_string(),
                "replica_requests".to_string(),
            ]
            .into_iter()
            .collect()
    {
        return Err("dedicated replica required".into());
    }
    tx.execute_batch("CREATE TABLE IF NOT EXISTS replica_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS replica_requests(id TEXT PRIMARY KEY,descriptor TEXT NOT NULL,receipt TEXT NOT NULL);").map_err(|e|e.to_string())?;
    let current_meta: BTreeMap<String, String> = tx
        .prepare("SELECT key,value FROM replica_metadata")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if !current_meta.is_empty() && current_meta != meta {
        return Err("different provider installation".into());
    }
    let current: BTreeMap<String, (String, String)> = tx
        .prepare("SELECT id,descriptor,receipt FROM replica_requests LIMIT 1025")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, (r.get(1)?, r.get(2)?))))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    for (id, (d, r)) in &current {
        crate::provider_replica::validate(id, d, r)?;
    }
    let before = e["before"].as_str().ok_or_else(invalid)?;
    let after = e["after"].as_str().ok_or_else(invalid)?;
    let ch = hash(&records_value(&current))?;
    if ch != before && ch != after {
        return Err("replica base mismatch".into());
    }
    if ch == after {
        if incoming.iter().any(|(k, v)| current.get(k) != Some(v)) || {
            let rest: BTreeMap<_, _> = current
                .iter()
                .filter(|(k, _)| !incoming.contains_key(*k))
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect();
            hash(&records_value(&rest))? != before
        } {
            return Err("invalid replay".into());
        }
    } else {
        let mut result = current.clone();
        for (k, v) in &incoming {
            if result.insert(k.clone(), v.clone()).is_some() {
                return Err("stale edit value".into());
            }
        }
        if hash(&records_value(&result))? != after {
            return Err("invalid result".into());
        }
    }
    if current.len()
        + incoming
            .keys()
            .filter(|k| !current.contains_key(*k))
            .count()
        > cap.unwrap()
    {
        return Err("over capacity".into());
    }
    if current_meta.is_empty() {
        for (k, v) in &meta {
            tx.execute("INSERT INTO replica_metadata VALUES(?,?)", params![k, v])
                .map_err(|e| e.to_string())?;
        }
    }
    for (k, (d, r)) in incoming {
        tx.execute(
            "INSERT OR IGNORE INTO replica_requests VALUES(?,?,?)",
            params![k, d, r],
        )
        .map_err(|e| e.to_string())?;
    }
    tx.commit().map_err(|e| e.to_string())?;
    Ok(after.to_string())
}
