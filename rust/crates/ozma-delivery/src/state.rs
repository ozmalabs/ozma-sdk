use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};

/// Store a versioned delivery-state value after validating its payload and authority.
pub fn put(
    db: &mut Connection,
    user: &str,
    app: &str,
    kind: &str,
    pin: &str,
    revision: &str,
    body: &[u8],
) -> Result<Value, u16> {
    const KINDS: &[&str] = &[
        "notes", "markdown", "contacts", "calendar", "writer", "sheets", "slides", "canvas",
        "draw", "document",
    ];
    if !KINDS.contains(&kind) {
        return Err(403);
    }
    let collection = matches!(
        kind,
        "writer" | "sheets" | "slides" | "canvas" | "draw" | "document"
    );
    let limit = if collection { 1_048_576 } else { 65_536 };
    if body.len()
        > if limit == 1_048_576 {
            2 * limit + 4096
        } else {
            limit
        }
    {
        return Err(413);
    }
    let request: Value = serde_json::from_slice(body).map_err(|_| 400u16)?;
    if kind == "document"
        && (request.get("principal").is_none() || request.get("revision").is_none())
    {
        return Err(400);
    }
    let value = request.get("value").and_then(Value::as_str).ok_or(400u16)?;
    let base = request
        .get("version")
        .and_then(Value::as_i64)
        .filter(|v| *v >= 0)
        .ok_or(400u16)?;
    if value.len() > limit {
        return Err(413);
    }
    if request
        .get("principal")
        .is_some_and(|p| p.as_str() != Some(user))
    {
        return Err(403);
    }
    if request
        .get("revision")
        .is_some_and(|r| r.as_str() != Some(revision))
    {
        return Err(409);
    }
    if matches!(kind, "contacts" | "calendar") {
        let items: Value = serde_json::from_str(value).map_err(|_| 400u16)?;
        if !items.as_array().is_some_and(|a| {
            a.iter().all(|item| {
                item.is_object()
                    && ["label", "value"]
                        .iter()
                        .all(|k| item.get(*k).is_some_and(Value::is_string))
            })
        }) {
            return Err(400);
        }
    }
    let mut document = None;
    let mut review = false;
    if collection {
        let office: Value = serde_json::from_str(value).map_err(|_| 400u16)?;
        if !office.is_object()
            || !office
                .get("files")
                .and_then(Value::as_array)
                .is_some_and(|files| {
                    files.iter().all(|f| {
                        f.is_object()
                            && f.get("name")
                                .and_then(Value::as_str)
                                .is_some_and(|s| !s.is_empty())
                            && f.get("data").is_some()
                    })
                })
        {
            return Err(400);
        }
        if kind == "slides" {
            for file in office["files"].as_array().unwrap() {
                if let Some(slides) = file["data"]["slides"].as_array() {
                    for motion in slides.iter().filter_map(|slide| slide.get("motion")) {
                        if !motion.as_object().is_some_and(|m| m.len() == 3)
                            || !matches!(motion["effect"].as_str(), Some("none" | "fade" | "lift"))
                            || !matches!(motion["easing"].as_str(), Some("linear" | "smoothstep"))
                            || !matches!(motion["durationMs"].as_u64(), Some(50..=5000))
                        {
                            return Err(400);
                        }
                    }
                }
            }
        }
        review = matches!(kind, "writer" | "document")
            && office["files"].as_array().is_some_and(|files| {
                files.iter().any(|file| {
                    file["data"]["suggestions"]
                        .as_array()
                        .is_some_and(|items| !items.is_empty())
                })
            });
        if kind == "document" {
            document = Some(office);
        }
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let granted = ozma_authority::granted_pin(&tx, user, app, kind)?.ok_or(403u16)?;
    if granted != pin {
        return Err(403);
    }
    let old: Option<i64> = tx
        .query_row(
            "SELECT version FROM state WHERE name=?1 AND app=?2",
            (user, app),
            |r| r.get(0),
        )
        .optional()
        .map_err(|_| 503u16)?;
    let current = old.unwrap_or(0);
    if current != base {
        return Err(409);
    }
    let version = base.checked_add(1).ok_or(409u16)?;
    let scope = serde_json::to_string(&[user, app]).map_err(|_| 503u16)?;
    let sha256 = format!("{:x}", Sha256::digest(value.as_bytes()));
    let mut receipt = json!({"pin":pin,"base":base,"version":version,"sha256":sha256});
    if review {
        receipt["reviewSubmitter"] = json!(user);
    }
    let point = ozma_delta::append(&tx, &scope, "org.ozma.delivery.state/1", &receipt)?;
    let bytes = serde_json::to_vec(&json!({"scope":scope,"point":point,"version":version}))
        .map_err(|_| 503u16)?;
    let now_ns: i64 = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| 503u16)?
        .as_nanos()
        .try_into()
        .map_err(|_| 503u16)?;
    ozma_queue::enqueue(&tx, "delivery.state", &point, &bytes, now_ns)?;
    if let Some(office) = document {
        use crate::api::{collection_count, DATA};
        if tx.table_exists(None, "count_sources").map_err(|_| 503u16)? {
            let mut stmt = tx
                .prepare("SELECT measure FROM count_sources WHERE app=? AND pin=? AND revision=?")
                .map_err(|_| 503u16)?;
            let measures = stmt
                .query_map((app, pin, &DATA.1), |r| r.get::<_, String>(0))
                .map_err(|_| 503u16)?;
            for measure in measures {
                let measure = measure.map_err(|_| 503u16)?;
                let total = collection_count(&office, &DATA.0["providers"][&measure], version);
                tx.execute(
                    "INSERT OR REPLACE INTO count_summary VALUES(?,?,?,?,?,?,?,?)",
                    (user, app, measure, pin, &DATA.1, version, &point, total),
                )
                .map_err(|_| 503u16)?;
            }
        }
    }
    let changed = tx.execute("INSERT INTO state(name,app,version,value) VALUES(?1,?2,?3,?4) ON CONFLICT(name,app) DO UPDATE SET version=excluded.version,value=excluded.value", (user,app,version,value)).map_err(|_| 503u16)?;
    if changed != 1 {
        return Err(503);
    }
    tx.commit().map_err(|_| 503u16)?;
    Ok(json!({"version":version,"value":value}))
}

/// Return up to 100 scoped ledger entries after the supplied cursor.
pub fn changes(db: &Connection, user: &str, app: &str, after: i64) -> Result<Value, u16> {
    let scope = serde_json::to_string(&[user, app]).map_err(|_| 503u16)?;
    let mut stmt = db
        .prepare("SELECT seq,point,ref,parents FROM delta_ledger WHERE scope=?1 AND seq>?2 ORDER BY seq LIMIT 100")
        .map_err(|_| 503u16)?;
    let rows = stmt
        .query_map((scope, after), |row| {
            Ok((
                row.get::<_, i64>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
                row.get::<_, String>(3)?,
            ))
        })
        .map_err(|_| 503u16)?;
    let mut result = Vec::new();
    for row in rows {
        let (cursor, point, reference, parents) = row.map_err(|_| 503u16)?;
        let reference: Value = serde_json::from_str(&reference).map_err(|_| 503u16)?;
        let parents: Value = serde_json::from_str(&parents).map_err(|_| 503u16)?;
        result.push(json!({"cursor":cursor,"point":point,"ref":reference,"parents":parents}));
    }
    Ok(Value::Array(result))
}
