use rusqlite::{params, Connection, OpenFlags};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, OpenOptions},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
};

fn hex64(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn canonical(v: &Value) -> Result<String, String> {
    match v {
        Value::Object(map) => {
            let mut entries: Vec<_> = map.iter().collect();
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

pub(crate) fn private(path: &Path, create: bool) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        if create {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
    }
    let mut options = OpenOptions::new();
    options
        .read(true)
        .write(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    if create {
        options.create(true).mode(0o600);
    }
    let f = options.open(path).map_err(|e| e.to_string())?;
    let m = f.metadata().map_err(|e| e.to_string())?;
    if !m.is_file()
        || m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o077 != 0
        || m.nlink() != 1
    {
        return Err("private ledger required".into());
    }
    Ok(())
}

fn valid_receipt(r: &Value, d: &Value) -> bool {
    let Some(m) = r.as_object() else { return false };
    m.len() == 6
        && [
            "schema",
            "id",
            "provider",
            "status",
            "reference",
            "acceptedAtMs",
        ]
        .iter()
        .all(|k| m.contains_key(*k))
        && r["schema"] == "org.ozma.maintenance-receipt/1"
        && r["id"] == d["id"]
        && r["provider"] == d["provider"]
        && r["status"] == "accepted"
        && r["reference"]
            .as_str()
            .is_some_and(|s| (1..=128).contains(&s.len()))
        && r["acceptedAtMs"].as_i64().is_some_and(|n| n > 0)
}

fn cancelled(r: &Value, d: &Value) -> bool {
    let Some(m) = r.as_object() else { return false };
    m.len() == 6
        && [
            "schema",
            "id",
            "provider",
            "status",
            "reference",
            "cancelledAtMs",
        ]
        .iter()
        .all(|k| m.contains_key(*k))
        && r["schema"] == "org.ozma.maintenance-cancellation/1"
        && r["id"] == d["id"]
        && r["provider"] == d["provider"]
        && r["status"] == "cancelled"
        && r["reference"]
            .as_str()
            .is_some_and(|s| (1..=128).contains(&s.len()))
        && r["cancelledAtMs"].as_i64().is_some_and(|n| n > 0)
}

pub fn validate(id: &str, descriptor: &str, receipt: &str) -> Result<(), String> {
    let d: Value = serde_json::from_str(descriptor).map_err(|_| "invalid provider decision")?;
    let r: Value = serde_json::from_str(receipt).map_err(|_| "invalid provider decision")?;
    let Some(m) = d.as_object() else {
        return Err("invalid provider decision".into());
    };
    let digest = format!("{:x}", Sha256::digest(descriptor.as_bytes()));
    if m.len() != 7
        || ![
            "schema",
            "operation",
            "id",
            "pin",
            "job",
            "provider",
            "evidence",
        ]
        .iter()
        .all(|k| m.contains_key(*k))
        || d["schema"] != "org.ozma.maintenance-operation/1"
        || d["provider"] != "remote-ledger"
        || d["operation"] != "record-service-request"
        || d["evidence"] != "accepted"
        || d["id"] != id
        || !hex64(id)
        || !d["pin"].as_str().is_some_and(hex64)
        || !d["job"].as_u64().is_some_and(|n| n > 0)
        || canonical(&d)? != descriptor
        || canonical(&r)? != receipt
        || !(valid_receipt(&r, &d) || cancelled(&r, &d))
        || r["reference"] != digest
    {
        return Err("invalid provider decision".into());
    }
    Ok(())
}

pub fn replicate(src: &Path, dst: &Path) -> Result<Value, String> {
    let src = if src.is_absolute() {
        src.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|e| e.to_string())?
            .join(src)
    };
    let dst = if dst.is_absolute() {
        dst.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|e| e.to_string())?
            .join(dst)
    };
    if src == dst {
        return Err("distinct source and destination required".into());
    }
    private(&src, false)?;
    if dst.exists() {
        private(&dst, false)?;
        let sm = fs::metadata(&src).map_err(|e| e.to_string())?;
        let dm = fs::metadata(&dst).map_err(|e| e.to_string())?;
        if sm.dev() == dm.dev() && sm.ino() == dm.ino() {
            return Err("distinct source and destination required".into());
        }
    }
    let source = Connection::open_with_flags(
        &src,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    source
        .busy_timeout(std::time::Duration::from_secs(3))
        .map_err(|e| e.to_string())?;
    source.execute_batch("BEGIN").map_err(|e| e.to_string())?;
    let meta: std::collections::BTreeMap<String, String> = source
        .prepare("SELECT key,value FROM maintenance_metadata LIMIT 3")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    let cap = meta
        .get("remote_capacity")
        .and_then(|s| s.parse::<u64>().ok());
    if meta.len() != 2
        || !meta.contains_key("installation")
        || !hex64(&meta["installation"])
        || !cap.is_some_and(|n| (1..=1024).contains(&n))
    {
        return Err("invalid provider metadata".into());
    }
    let mut stmt = source
        .prepare("SELECT id,descriptor,receipt FROM maintenance_requests LIMIT 1025")
        .map_err(|e| e.to_string())?;
    let rows: Vec<(String, String, String)> = stmt
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if rows.len() as u64 > cap.unwrap() {
        return Err("ledger exceeds capacity".into());
    }
    for (id, d, r) in &rows {
        validate(id, d, r)?;
    }
    drop(stmt);
    drop(source);

    private(&dst, true)?;
    let mut db = Connection::open_with_flags(
        &dst,
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    db.busy_timeout(std::time::Duration::from_secs(3))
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
    tx.execute_batch("CREATE TABLE IF NOT EXISTS replica_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS replica_requests(id TEXT PRIMARY KEY,descriptor TEXT NOT NULL,receipt TEXT NOT NULL);").map_err(|e| e.to_string())?;
    if !tables.is_empty() {
        let existing: std::collections::BTreeMap<String, String> = tx
            .prepare("SELECT key,value FROM replica_metadata")
            .map_err(|e| e.to_string())?
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
            .map_err(|e| e.to_string())?
            .collect::<Result<_, _>>()
            .map_err(|e| e.to_string())?;
        if existing != meta {
            return Err("different provider installation".into());
        }
    }
    for (k, v) in &meta {
        tx.execute(
            "INSERT OR IGNORE INTO replica_metadata VALUES(?,?)",
            params![k, v],
        )
        .map_err(|e| e.to_string())?;
    }
    let existing: Vec<(String, String, String)> = tx
        .prepare("SELECT id,descriptor,receipt FROM replica_requests")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    let incoming: std::collections::BTreeMap<_, _> =
        rows.iter().map(|(i, d, r)| (i, (d, r))).collect();
    if existing
        .iter()
        .any(|(i, d, r)| incoming.get(i).copied() != Some((d, r)))
    {
        return Err("missing or changed decision".into());
    }
    let mut added = 0;
    for (i, d, r) in &rows {
        added += tx
            .execute(
                "INSERT OR IGNORE INTO replica_requests VALUES(?,?,?)",
                params![i, d, r],
            )
            .map_err(|e| e.to_string())?;
    }
    tx.commit().map_err(|e| e.to_string())?;
    Ok(json!({"installation":meta["installation"],"total":rows.len(),"added":added}))
}
