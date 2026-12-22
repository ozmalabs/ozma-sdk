use rusqlite::{params, Connection, OptionalExtension};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::fs;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

const OPERATION_SCHEMA: &str = "org.ozma.maintenance-operation/1";
const RECEIPT_SCHEMA: &str = "org.ozma.maintenance-receipt/1";

pub struct Ledger {
    connection: Connection,
    capacity: u64,
}

impl Ledger {
    pub fn open(path: &Path, capacity: u64) -> Result<Self, String> {
        if !(1..=1024).contains(&capacity) {
            return Err("capacity must be an integer in 1..1024".into());
        }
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
        let mut connection = Connection::open_with_flags(
            path,
            rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
        )
        .map_err(|e| e.to_string())?;
        connection
            .busy_timeout(std::time::Duration::from_secs(3))
            .map_err(|e| e.to_string())?;
        let tx = connection
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|e| e.to_string())?;
        tx.execute_batch("CREATE TABLE IF NOT EXISTS maintenance_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS maintenance_requests (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, receipt TEXT NOT NULL);")
            .map_err(|e| e.to_string())?;
        let existing: Option<String> = tx
            .query_row(
                "SELECT value FROM maintenance_metadata WHERE key='capacity'",
                [],
                |r| r.get(0),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        match existing {
            None => {
                if tx.query_row("SELECT EXISTS(SELECT 1 FROM maintenance_metadata WHERE key='remote_capacity')",[],|r|r.get::<_,bool>(0)).map_err(|e|e.to_string())? {return Err("dedicated local ledger required".into())}
                tx.execute(
                    "INSERT INTO maintenance_metadata(key,value) VALUES ('capacity',?)",
                    [capacity.to_string()],
                )
                .map_err(|e| e.to_string())?;
            }
            Some(v) if v == capacity.to_string() => {}
            Some(_) => return Err("ledger was opened with a different capacity".into()),
        }
        tx.commit().map_err(|e| e.to_string())?;
        Ok(Self {
            connection,
            capacity,
        })
    }

    pub fn lookup(&self, descriptor: &Value) -> Result<Option<Value>, String> {
        validate(descriptor)?;
        let id = descriptor["id"].as_str().unwrap();
        let encoded = canonical(descriptor)?;
        let row: Option<(String, String)> = self
            .connection
            .query_row(
                "SELECT descriptor,receipt FROM maintenance_requests WHERE id=?",
                [id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        match row {
            None => Ok(None),
            Some((stored, receipt)) if stored == encoded => {
                checked_receipt(&receipt, &encoded).map(Some)
            }
            Some(_) => Err("conflicting descriptor for operation id".into()),
        }
    }

    pub fn submit(&mut self, descriptor: &Value) -> Result<Value, String> {
        validate(descriptor)?;
        let encoded = canonical(descriptor)?;
        let tx = self
            .connection
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|e| e.to_string())?;
        let id = descriptor["id"].as_str().unwrap();
        let row: Option<(String, String)> = tx
            .query_row(
                "SELECT descriptor,receipt FROM maintenance_requests WHERE id=?",
                [id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        if let Some((stored, receipt)) = row {
            if stored != encoded {
                return Err("conflicting descriptor for operation id".into());
            }
            return checked_receipt(&receipt, &encoded);
        }
        let count: u64 = tx
            .query_row("SELECT COUNT(*) FROM maintenance_requests", [], |r| {
                r.get(0)
            })
            .map_err(|e| e.to_string())?;
        if count >= self.capacity {
            return Err("full".into());
        }
        let accepted_at = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|e| e.to_string())?
            .as_millis() as u64;
        let digest = Sha256::digest(encoded.as_bytes());
        let receipt = serde_json::json!({"schema":RECEIPT_SCHEMA,"id":id,"provider":"local-ledger","status":"accepted","reference":format!("{digest:x}"),"acceptedAtMs":accepted_at});
        tx.execute(
            "INSERT INTO maintenance_requests(id,descriptor,receipt) VALUES (?,?,?)",
            params![id, encoded, canonical(&receipt)?],
        )
        .map_err(|e| e.to_string())?;
        tx.commit().map_err(|e| e.to_string())?;
        Ok(receipt)
    }
}

fn checked_receipt(raw: &str, encoded: &str) -> Result<Value, String> {
    let receipt: Value = serde_json::from_str(raw).map_err(|_| "invalid ledger receipt")?;
    if receipt["reference"] != format!("{:x}", Sha256::digest(encoded.as_bytes())) {
        return Err("invalid ledger reference".into());
    }
    Ok(receipt)
}

fn validate(v: &Value) -> Result<(), String> {
    let bad = || "unsupported maintenance operation descriptor".to_string();
    let o = v.as_object().ok_or_else(bad)?;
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
        || o["schema"] != OPERATION_SCHEMA
        || o["operation"] != "record-service-request"
        || !hex64(o["id"].as_str().unwrap_or(""))
        || !hex64(o["pin"].as_str().unwrap_or(""))
        || o["job"].as_u64().is_none_or(|n| n == 0)
        || o["provider"] != "local-ledger"
        || o["evidence"] != "accepted"
    {
        return Err(bad());
    }
    Ok(())
}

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
