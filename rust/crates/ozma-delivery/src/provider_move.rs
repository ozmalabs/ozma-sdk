use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs, os::unix::fs::MetadataExt, path::Path};

fn canonical(v: &Value) -> Result<String, String> {
    match v {
        Value::Object(m) => Ok(format!(
            "{{{}}}",
            m.iter()
                .map(|(k, v)| Ok(format!(
                    "{}:{}",
                    serde_json::to_string(k).map_err(|e| e.to_string())?,
                    canonical(v)?
                )))
                .collect::<Result<Vec<_>, String>>()?
                .join(",")
        )),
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
fn event(db: &Connection, direction: &str) -> Result<Option<Value>, String> {
    db.query_row(
        "SELECT evidence FROM provider_handoff WHERE direction=?",
        [direction],
        |r| r.get::<_, String>(0),
    )
    .optional()
    .map_err(|e| e.to_string())?
    .map(|s| serde_json::from_str(&s).map_err(|e| e.to_string()))
    .transpose()
}
fn no_alias(a: &Path, b: &Path) -> Result<(), String> {
    let aa = fs::canonicalize(a).map_err(|e| e.to_string())?;
    let bb = fs::canonicalize(b).map_err(|e| e.to_string())?;
    let am = fs::metadata(&aa).map_err(|e| e.to_string())?;
    let bm = fs::metadata(&bb).map_err(|e| e.to_string())?;
    if aa == bb || (am.dev(), am.ino()) == (bm.dev(), bm.ino()) {
        return Err("distinct mounted ledgers required".into());
    }
    Ok(())
}
fn prepare(path: &Path) -> Result<Value, String> {
    if path.exists() {
        return Err("target already exists".into());
    }
    let mut opts = fs::OpenOptions::new();
    use std::os::unix::fs::OpenOptionsExt;
    opts.write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW);
    drop(opts.open(path).map_err(|e| e.to_string())?);
    let db = crate::provider_store::open(path)?;
    let tx = db.unchecked_transaction().map_err(|e| e.to_string())?;
    tx.execute_batch("CREATE TABLE provider_handoff(direction TEXT PRIMARY KEY,evidence TEXT NOT NULL); CREATE TRIGGER block_unactivated BEFORE INSERT ON provider_credentials BEGIN SELECT RAISE(ABORT,'unactivated target'); END;").map_err(|e| e.to_string())?;
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|e| e.to_string())?;
    let nonce = bytes.iter().map(|b| format!("{b:02x}")).collect::<String>();
    tx.execute(
        "INSERT INTO provider_handoff VALUES('prepared',?)",
        [canonical(&json!(nonce))?],
    )
    .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(json!({"target":nonce}))
}
fn transfer(
    source: &Path,
    target: &Path,
    replica: &Path,
    expected: &str,
    nonce: &str,
) -> Result<Value, String> {
    if !source.is_file() || !target.is_file() {
        return Err("distinct mounted ledgers required".into());
    }
    no_alias(source, target)?;
    if replica.exists() {
        no_alias(source, replica)?;
        no_alias(target, replica)?;
    }
    let mut dst = crate::provider_store::open(target)?;
    let dtx = dst
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    if event(&dtx, "prepared")?.as_ref() != Some(&json!(nonce)) || nonce.is_empty() {
        return Err("wrong target".into());
    }
    let active = event(&dtx, "activated")?;
    if active.is_none()
        && (dtx
            .query_row("SELECT count(*) FROM maintenance_requests", [], |r| {
                r.get::<_, u64>(0)
            })
            .map_err(|e| e.to_string())?
            != 0
            || dtx
                .query_row("SELECT count(*) FROM provider_credentials", [], |r| {
                    r.get::<_, u64>(0)
                })
                .map_err(|e| e.to_string())?
                != 0)
    {
        return Err("nonempty target".into());
    }
    let mut src = crate::provider_store::open(source)?;
    let stx = src
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    if stx
        .table_exists(None, "provider_owner")
        .map_err(|e| e.to_string())?
    {
        return Err("use witnessed recovery".into());
    }
    stx.execute_batch("CREATE TABLE IF NOT EXISTS provider_handoff(direction TEXT PRIMARY KEY,evidence TEXT NOT NULL)").map_err(|e|e.to_string())?;
    let meta: BTreeMap<String, String> = stx
        .prepare("SELECT key,value FROM maintenance_metadata")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if meta.get("installation").map(String::as_str) != Some(expected)
        || !meta.contains_key("remote_capacity")
    {
        return Err("wrong source".into());
    }
    let retired = event(&stx, "retired")?;
    if retired.as_ref().is_some_and(|r| r["target"] != nonce) {
        return Err("already transferred".into());
    }
    if let Some(a) = active {
        if retired.as_ref() != Some(&a) {
            return Err("handoff conflict".into());
        }
        return Ok(a);
    }
    let rows: BTreeMap<String, Value> = stx
        .prepare("SELECT id,descriptor,receipt FROM maintenance_requests LIMIT 1025")
        .map_err(|e| e.to_string())?
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                json!([r.get::<_, String>(1)?, r.get::<_, String>(2)?]),
            ))
        })
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if rows.len()
        > meta["remote_capacity"]
            .parse::<usize>()
            .map_err(|_| "invalid ledger")?
    {
        return Err("invalid ledger".into());
    }
    let ident = fs::metadata(target).map_err(|e| e.to_string())?;
    let evidence = json!({"schema":"org.ozma.provider-transfer/1","installation":expected,"target":nonce,"device":ident.dev(),"inode":ident.ino(),"count":rows.len(),"digest":format!("{:x}",Sha256::digest(canonical(&json!(rows))?.as_bytes()))});
    if retired.as_ref().is_some_and(|r| r != &evidence) {
        return Err("source changed".into());
    }
    if retired.is_none() {
        stx.execute(
            "INSERT INTO provider_handoff VALUES('retired',?)",
            [canonical(&evidence)?],
        )
        .map_err(|e| e.to_string())?;
        stx.execute("DELETE FROM provider_credentials", [])
            .map_err(|e| e.to_string())?;
        stx.execute_batch("CREATE TRIGGER retired_provider_credentials BEFORE INSERT ON provider_credentials BEGIN SELECT RAISE(ABORT,'retired installation'); END; CREATE TRIGGER retired_maintenance_requests BEFORE INSERT ON maintenance_requests BEGIN SELECT RAISE(ABORT,'retired installation'); END;").map_err(|e|e.to_string())?;
    }
    stx.commit().map_err(|e| e.to_string())?;
    crate::provider_replica::replicate(source, replica)?;
    let replica_db = Connection::open_with_flags(
        replica,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    replica_db
        .execute_batch("BEGIN")
        .map_err(|e| e.to_string())?;
    let copied: BTreeMap<String, String> = replica_db
        .prepare("SELECT key,value FROM replica_metadata")
        .map_err(|e| e.to_string())?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    let records: BTreeMap<String, Value> = replica_db
        .prepare("SELECT id,descriptor,receipt FROM replica_requests")
        .map_err(|e| e.to_string())?
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                json!([r.get::<_, String>(1)?, r.get::<_, String>(2)?]),
            ))
        })
        .map_err(|e| e.to_string())?
        .collect::<Result<_, _>>()
        .map_err(|e| e.to_string())?;
    if copied != meta || records != rows {
        return Err("incomplete replica".into());
    }
    let tx = dtx;
    tx.execute("DELETE FROM maintenance_metadata", [])
        .map_err(|e| e.to_string())?;
    for (k, v) in &meta {
        tx.execute(
            "INSERT INTO maintenance_metadata VALUES(?,?)",
            params![k, v],
        )
        .map_err(|e| e.to_string())?;
    }
    for (id, v) in &records {
        tx.execute(
            "INSERT INTO maintenance_requests VALUES(?,?,?)",
            params![id, v[0].as_str(), v[1].as_str()],
        )
        .map_err(|e| e.to_string())?;
    }
    tx.execute(
        "INSERT INTO provider_handoff VALUES('activated',?)",
        [canonical(&evidence)?],
    )
    .map_err(|e| e.to_string())?;
    tx.execute_batch("DROP TRIGGER block_unactivated")
        .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(evidence)
}
pub fn run(args: &[String]) -> Result<(), String> {
    let out=match args { [op,target] if op=="prepare"=>prepare(Path::new(target))?, [op,source,target,replica,installation,nonce] if op=="move"=>transfer(Path::new(source),Path::new(target),Path::new(replica),installation,nonce)?, _=>return Err("usage: provider prepare TARGET | provider move SOURCE TARGET REPLICA INSTALLATION NONCE".into()) };
    println!(
        "{}",
        serde_json::to_string(&out).map_err(|e| e.to_string())?
    );
    Ok(())
}
