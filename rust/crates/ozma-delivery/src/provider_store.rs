use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

const TOKEN_CHARS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";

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
            let body = entries
                .into_iter()
                .map(|(k, v)| {
                    Ok(format!(
                        "{}:{}",
                        serde_json::to_string(k).map_err(|e| e.to_string())?,
                        canonical(v)?
                    ))
                })
                .collect::<Result<Vec<_>, String>>()?
                .join(",");
            Ok(format!("{{{body}}}"))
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

fn random_hex32() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|e| e.to_string())?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

fn random_secret() -> Result<String, String> {
    use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|e| e.to_string())?;
    Ok(URL_SAFE_NO_PAD.encode(bytes))
}

pub fn status(path: &Path) -> Result<Value, String> {
    if !path.is_file() {
        return Err("missing ledger".into());
    }
    let db = open(path)?;
    let ownership = if db
        .table_exists(None, "provider_owner")
        .map_err(|e| e.to_string())?
    {
        let epoch: i64 = db
            .query_row("SELECT epoch FROM provider_owner", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        json!({"epoch":epoch,"current":crate::provider_authority::connect(&db,path).is_ok()})
    } else {
        Value::Null
    };
    db.query_row("SELECT value,(SELECT value FROM maintenance_metadata WHERE key='installation'),(SELECT count(*) FROM maintenance_requests),(SELECT count(*) FROM maintenance_requests WHERE json_extract(receipt,'$.status')='cancelled'),(SELECT count(*) FROM provider_credentials WHERE expires>unixepoch()),(SELECT page_count*page_size FROM pragma_page_count(),pragma_page_size()) FROM maintenance_metadata WHERE key='remote_capacity'",[],|r|{
        let used=r.get::<_,u64>(2)?;
        let capacity=r.get::<_,String>(0)?.parse::<u64>().unwrap_or_default();
        Ok(json!({"installation":r.get::<_,String>(1)?,"capacity":capacity,"used":used,"remaining":capacity.saturating_sub(used),"cancelled":r.get::<_,u64>(3)?,"activeCredentials":r.get::<_,u64>(4)?,"databaseBytes":r.get::<_,u64>(5)?,"ownership":ownership}))
    }).map_err(|_|"invalid remote provider store".into())
}

pub(crate) fn open(path: &Path) -> Result<Connection, String> {
    open_site(path, false)
}
fn open_site(path: &Path, allow_quorum: bool) -> Result<Connection, String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let file = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|e| e.to_string())?;
    let meta = file.metadata().map_err(|e| e.to_string())?;
    if !meta.is_file()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & 0o077 != 0
        || meta.nlink() != 1
    {
        return Err("private ledger required".into());
    }
    drop(file);
    let conn = Connection::open_with_flags(
        path,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    conn.busy_timeout(std::time::Duration::from_secs(3))
        .map_err(|e| e.to_string())?;
    if !allow_quorum
        && conn
            .table_exists(None, "provider_quorum")
            .map_err(|e| e.to_string())?
    {
        return Err("dedicated quorum ledger".into());
    }
    conn.execute_batch("CREATE TABLE IF NOT EXISTS provider_credentials (handle TEXT PRIMARY KEY, digest TEXT NOT NULL, pin TEXT NOT NULL, expires INTEGER NOT NULL, capacity INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS maintenance_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS maintenance_requests (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, receipt TEXT NOT NULL);") .map_err(|e| e.to_string())?;
    Ok(conn)
}

pub(crate) fn installation(tx: &Connection) -> Result<String, String> {
    tx.execute(
        "INSERT OR IGNORE INTO maintenance_metadata(key,value) VALUES('installation',?)",
        [random_hex32()?],
    )
    .map_err(|e| e.to_string())?;
    tx.query_row(
        "SELECT value FROM maintenance_metadata WHERE key='installation'",
        [],
        |r| r.get(0),
    )
    .map_err(|e| e.to_string())
}

fn now() -> Result<u64, String> {
    Ok(SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_secs())
}

pub fn issue(
    path: &Path,
    pin: &str,
    ttl: u64,
    capacity: u64,
    reader: bool,
) -> Result<Value, String> {
    if !hex64(pin) {
        return Err("pin must be 64 lowercase hexadecimal characters".into());
    }
    if !(1..=86400).contains(&ttl) {
        return Err("ttl must be an integer in 1..86400".into());
    }
    if !(1..=1024).contains(&capacity) {
        return Err("capacity must be an integer in 1..1024".into());
    }
    let mut conn = open_site(path, !reader)?;
    let guarded = crate::provider_authority::connect(&conn, path).map_err(|e| e.to_string())?;
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    crate::provider_authority::check(&tx, guarded).map_err(|e| e.to_string())?;
    tx.execute(
        "DELETE FROM provider_credentials WHERE expires<=?",
        [now()? as i64],
    )
    .map_err(|e| e.to_string())?;
    let n: u64 = tx
        .query_row("SELECT count(*) FROM provider_credentials", [], |r| {
            r.get(0)
        })
        .map_err(|e| e.to_string())?;
    if n >= 16 {
        return Err("credential limit reached".into());
    }
    installation(&tx)?;
    tx.execute(
        "INSERT OR IGNORE INTO maintenance_metadata VALUES('remote_capacity',?)",
        [capacity.to_string()],
    )
    .map_err(|e| e.to_string())?;
    let fixed: String = tx
        .query_row(
            "SELECT value FROM maintenance_metadata WHERE key='remote_capacity'",
            [],
            |r| r.get(0),
        )
        .map_err(|e| e.to_string())?;
    let local: bool = tx
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM maintenance_metadata WHERE key='capacity')",
            [],
            |r| r.get(0),
        )
        .map_err(|e| e.to_string())?;
    if fixed != capacity.to_string() || local {
        return Err("dedicated remote ledger with fixed capacity required".into());
    }
    let handle = random_hex32()?;
    let secret = random_secret()?;
    let digest = if reader {
        format!("reader:{:x}", Sha256::digest(secret.as_bytes()))
    } else {
        format!("{:x}", Sha256::digest(secret.as_bytes()))
    };
    tx.execute(
        "INSERT INTO provider_credentials(handle,digest,pin,expires,capacity) VALUES(?,?,?,?,?)",
        params![handle, digest, pin, (now()? + ttl) as i64, capacity],
    )
    .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(json!({"handle":handle,"secret":secret}))
}

pub fn revoke(path: &Path, handle: &str) -> Result<bool, String> {
    let mut conn = open_site(path, true)?;
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    installation(&tx)?;
    let n = tx
        .execute("DELETE FROM provider_credentials WHERE handle=?", [handle])
        .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(n == 1)
}

use crate::provider_quorum::Quorum;
pub fn bind_site(q: &Quorum) -> Result<(), Box<dyn std::error::Error>> {
    let mut conn = open_site(Path::new(&q.ledger), true)?;
    let tx = conn.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if tx.table_exists(None, "provider_owner")?
        || tx.table_exists(None, "provider_handoff")?
        || tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM maintenance_requests)",
            [],
            |r| r.get::<_, bool>(0),
        )?
    {
        return Err("fresh dedicated site required".into());
    }
    tx.execute_batch("CREATE TABLE IF NOT EXISTS provider_quorum(installation TEXT PRIMARY KEY,owner TEXT); INSERT OR IGNORE INTO maintenance_metadata VALUES('quorum','1'); CREATE TRIGGER IF NOT EXISTS quorum_only BEFORE INSERT ON maintenance_requests BEGIN SELECT RAISE(ABORT,'quorum required'); END;")?;
    tx.execute(
        "INSERT INTO provider_quorum SELECT ?,? WHERE NOT EXISTS(SELECT 1 FROM provider_quorum)",
        params![q.installation, q.owner],
    )?;
    check_site(&tx, q)?;
    tx.commit()?;
    Ok(())
}
fn check_site(tx: &Connection, q: &Quorum) -> Result<(), String> {
    if !tx
        .query_row(
            "SELECT count(*)=1 AND min(installation=? AND owner=?) FROM provider_quorum",
            params![q.installation, q.owner],
            |r| r.get::<_, bool>(0),
        )
        .unwrap_or(false)
    {
        return Err("wrong quorum binding".into());
    }
    Ok(())
}
pub fn process(
    path: &Path,
    quorum: Option<&Quorum>,
    secret: &str,
    route: &str,
    body: &Value,
) -> Result<(u16, Option<Value>), String> {
    if !route.starts_with("/provider/") {
        return Ok((404, None));
    }
    if secret.len() != 43 || !secret.bytes().all(|b| TOKEN_CHARS.contains(&b)) {
        return Ok((401, None));
    }
    if route == "/provider/capabilities" {
        if body != &json!({}) {
            return Ok((400, None));
        }
    } else if ![
        "/provider/lookup",
        "/provider/submit",
        "/provider/cancel",
        "/provider/evidence",
    ]
    .contains(&route)
    {
        return Ok((404, None));
    }
    if quorum.is_some() && route == "/provider/evidence" {
        return Ok((403, None));
    }
    let mut conn = open_site(path, quorum.is_some())?;
    let digest = format!("{:x}", Sha256::digest(secret.as_bytes()));
    let guarded = crate::provider_authority::connect(&conn, path).map_err(|e| e.to_string())?;
    let tx = conn
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|e| e.to_string())?;
    crate::provider_authority::check(&tx, guarded).map_err(|e| e.to_string())?;
    let install = if let Some(q) = quorum {
        check_site(&tx, q)?;
        q.installation.clone()
    } else {
        installation(&tx)?
    };
    let row: Option<(String, u64)> = tx
        .query_row(
            "SELECT pin,capacity FROM provider_credentials WHERE digest=? AND expires>?",
            params![
                if route == "/provider/evidence" {
                    format!("reader:{digest}")
                } else {
                    digest.clone()
                },
                now()? as i64
            ],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    let row = if row.is_none() && route == "/provider/capabilities" {
        tx.query_row(
            "SELECT pin,capacity FROM provider_credentials WHERE digest=? AND expires>?",
            params![format!("reader:{digest}"), now()?],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?
    } else {
        row
    };
    let Some((pin, capacity)) = row else {
        return Ok((403, None));
    };
    if quorum.is_some_and(|q| q.pin != pin || q.capacity != capacity as i64) {
        return Ok((403, None));
    }
    if route == "/provider/evidence" {
        let Some(offset) = body["offset"].as_u64().filter(|n| *n <= capacity) else {
            return Ok((400, None));
        };
        if !body.as_object().is_some_and(|v| v.len() == 3)
            || body["installation"] != install
            || body["pin"] != pin
        {
            return Ok((403, None));
        }
        let rows=tx.prepare("SELECT descriptor,receipt FROM maintenance_requests WHERE json_extract(descriptor,'$.pin')=? ORDER BY rowid LIMIT 4 OFFSET ?").map_err(|e|e.to_string())?.query_map(params![pin,offset],|r|Ok([r.get::<_,String>(0)?,r.get::<_,String>(1)?])).map_err(|e|e.to_string())?.collect::<Result<Vec<_>,_>>().map_err(|e|e.to_string())?;
        return Ok((
            200,
            Some(
                json!({"schema":"org.ozma.provider-page/1","installation":install,"pin":pin,"offset":offset,"records":rows}),
            ),
        ));
    }
    if route == "/provider/capabilities" {
        let count: u64 = if let Some(q) = quorum {
            capacity - q.remaining()? as u64
        } else {
            tx.query_row("SELECT COUNT(*) FROM maintenance_requests", [], |r| {
                r.get(0)
            })
            .map_err(|e| e.to_string())?
        };
        tx.commit().map_err(|e| e.to_string())?;
        return Ok((
            200,
            Some(
                json!({"schema":"org.ozma.maintenance-provider/1","provider":"remote-ledger","operation":"record-service-request","evidence":"accepted","pin":pin,"capacity":capacity,"remaining":capacity.saturating_sub(count),"installation":install}),
            ),
        ));
    }
    let Some(o) = body.as_object() else {
        return Ok((400, None));
    };
    let keys = [
        "schema",
        "operation",
        "id",
        "pin",
        "job",
        "provider",
        "evidence",
    ];
    if o.len() != keys.len()
        || keys.iter().any(|k| !o.contains_key(*k))
        || body["schema"] != "org.ozma.maintenance-operation/1"
        || body["operation"] != "record-service-request"
        || !hex64(body["id"].as_str().unwrap_or(""))
        || body["pin"] != pin
        || !hex64(body["pin"].as_str().unwrap_or(""))
        || body["job"].as_u64().is_none_or(|n| n == 0)
        || body["provider"] != "remote-ledger"
        || body["evidence"] != "accepted"
    {
        return Ok((if body["pin"] != pin { 403 } else { 400 }, None));
    }
    if let Some(q) = quorum {
        let (status, result) = q.decide(body, &route[10..])?;
        return Ok((status, (!result.is_null()).then_some(result)));
    }
    let encoded = canonical(body)?;
    let existing: Option<(String, String)> = tx
        .query_row(
            "SELECT descriptor,receipt FROM maintenance_requests WHERE id=?",
            [body["id"].as_str().unwrap()],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    if let Some((stored, receipt)) = existing {
        if stored != encoded {
            return Ok((409, None));
        }
        return Ok((
            200,
            Some(serde_json::from_str(&receipt).map_err(|e| e.to_string())?),
        ));
    }
    if route.ends_with("/lookup") {
        return Ok((204, None));
    }
    let count: u64 = tx
        .query_row("SELECT COUNT(*) FROM maintenance_requests", [], |r| {
            r.get(0)
        })
        .map_err(|e| e.to_string())?;
    if count >= capacity {
        return Ok((507, None));
    }
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as u64;
    let mut receipt = json!({"schema":"org.ozma.maintenance-receipt/1","id":body["id"],"provider":"remote-ledger","status":"accepted","reference":format!("{:x}",Sha256::digest(encoded.as_bytes())),"acceptedAtMs":millis});
    if route.ends_with("/cancel") {
        receipt["status"] = json!("cancelled");
        receipt["schema"] = json!("org.ozma.maintenance-cancellation/1");
        receipt
            .as_object_mut()
            .unwrap()
            .insert("cancelledAtMs".into(), json!(millis));
        receipt.as_object_mut().unwrap().remove("acceptedAtMs");
    }
    if guarded {
        tx.execute(
            "INSERT INTO witness.decisions VALUES(?,?,?)",
            params![body["id"].as_str().unwrap(), encoded, canonical(&receipt)?],
        )
        .map_err(|_| "witness refused decision")?;
        tx.execute_batch("DROP TRIGGER require_witness")
            .map_err(|e| e.to_string())?;
    }
    tx.execute(
        "INSERT INTO maintenance_requests(id,descriptor,receipt) VALUES(?,?,?)",
        params![body["id"].as_str().unwrap(), encoded, canonical(&receipt)?],
    )
    .map_err(|e| e.to_string())?;
    if guarded {
        tx.execute_batch("CREATE TRIGGER require_witness BEFORE INSERT ON maintenance_requests BEGIN SELECT RAISE(ABORT,'witness required');END;").map_err(|e|e.to_string())?;
    }
    tx.commit().map_err(|e| e.to_string())?;
    Ok((200, Some(receipt)))
}
