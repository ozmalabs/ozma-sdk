use rusqlite::{params, OptionalExtension};
use serde_json::{json, Value};

pub fn admin(
    db: &mut rusqlite::Connection,
    channel: &str,
    op: &str,
    args: &Value,
) -> Result<Value, u16> {
    if channel.is_empty() || channel.len() > 255 || channel.as_bytes().contains(&0) {
        return Err(400);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now().map_err(|_| 503u16)?;
    let result = match op {
        "configure" => {
            let max_items = optional_positive(args, "max_items")?;
            let max_bytes = optional_positive(args, "max_bytes")?;
            let slots = optional_positive(args, "slots")?;
            let state: Option<String> = tx
                .query_row(
                    "SELECT state FROM ozmaqueue_policy WHERE channel=?",
                    [channel],
                    |r| r.get(0),
                )
                .optional()
                .map_err(|_| 503u16)?;
            if state.is_some_and(|s| s != "active") {
                return Err(409);
            }
            tx.execute("INSERT INTO ozmaqueue_policy(channel,max_items,max_bytes,slots,state) VALUES(?,?,?,?,'active') ON CONFLICT(channel) DO UPDATE SET max_items=excluded.max_items,max_bytes=excluded.max_bytes,slots=excluded.slots", params![channel,max_items,max_bytes,slots]).map_err(|_| 503u16)?;
            json!({})
        }
        "drain" => {
            let state: Option<String> = tx
                .query_row(
                    "SELECT state FROM ozmaqueue_policy WHERE channel=?",
                    [channel],
                    |r| r.get(0),
                )
                .optional()
                .map_err(|_| 503u16)?;
            if state.as_deref() == Some("retired") {
                return Err(409);
            }
            tx.execute("INSERT INTO ozmaqueue_policy(channel,state) VALUES(?,'draining') ON CONFLICT(channel) DO UPDATE SET state='draining'", [channel]).map_err(|_| 503u16)?;
            json!({})
        }
        "retire" => {
            tx.execute("UPDATE ozmaqueue SET status='expired',body=NULL,checkpoint=NULL,token=NULL WHERE channel=? AND expires_ns IS NOT NULL AND expires_ns<=? AND status IN ('ready','leased','running')", params![channel,now]).map_err(|_| 503u16)?;
            let n: i64 = tx.query_row("SELECT count(*) FROM ozmaqueue WHERE channel=? AND status IN ('ready','leased','running')", [channel], |r| r.get(0)).map_err(|_| 503u16)?;
            if n != 0 {
                return Err(409);
            }
            tx.execute("INSERT INTO ozmaqueue_policy(channel,state) VALUES(?,'retired') ON CONFLICT(channel) DO UPDATE SET state='retired'", [channel]).map_err(|_| 503u16)?;
            json!({})
        }
        "redrive" | "discard_dead" => {
            let id = required_string(args, "id")?;
            if op == "redrive" {
                let state: Option<String> = tx
                    .query_row(
                        "SELECT state FROM ozmaqueue_policy WHERE channel=?",
                        [channel],
                        |r| r.get(0),
                    )
                    .optional()
                    .map_err(|_| 503u16)?;
                if state.as_deref() == Some("retired") {
                    return Err(409);
                }
            }
            let (sql, outcome) = if op == "redrive" {
                ("UPDATE ozmaqueue SET status='ready',ready=?,attempts=0 WHERE channel=? AND id=? AND status='dead'", "redrive")
            } else {
                ("UPDATE ozmaqueue SET status='discarded',body=NULL,checkpoint=NULL,token=NULL WHERE channel=? AND id=? AND status='dead'", "dead-discarded")
            };
            let changed = if op == "redrive" {
                tx.execute(sql, params![now, channel, id])
            } else {
                tx.execute(sql, params![channel, id])
            }
            .map_err(|_| 503u16)?;
            if changed != 1 {
                return Err(409);
            }
            tx.execute("INSERT INTO ozmaqueue_audit(channel,message_id,at,actor,outcome) VALUES(?,?,?,'local',?)", params![channel,id,now,outcome]).map_err(|_| 503u16)?;
            json!({})
        }
        "counts" => {
            let mut stmt = tx
                .prepare("SELECT status,count(*) FROM ozmaqueue WHERE channel=? GROUP BY status")
                .map_err(|_| 503u16)?;
            let rows = stmt
                .query_map([channel], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
                })
                .map_err(|_| 503u16)?;
            let mut counts = serde_json::Map::new();
            for row in rows {
                let (s, n) = row.map_err(|_| 503u16)?;
                counts.insert(s, json!(n));
            }
            Value::Object(counts)
        }
        "enqueue" => {
            let id = required_string(args, "id")?;
            let body_value = args.get("body").and_then(Value::as_array).ok_or(400u16)?;
            let mut body = Vec::with_capacity(body_value.len());
            for v in body_value {
                let n = v.as_u64().filter(|n| *n <= 255).ok_or(400u16)?;
                body.push(n as u8);
            }
            let due = optional_nonnegative(args, "due_ns")?;
            let expires = optional_nonnegative(args, "expires_ns")?;
            let old: Option<Vec<u8>> = tx
                .query_row(
                    "SELECT digest FROM ozmaqueue WHERE channel=? AND id=?",
                    params![channel, id],
                    |r| r.get(0),
                )
                .optional()
                .map_err(|_| 503u16)?;
            crate::enqueue(&tx, channel, id, &body, now)?;
            if old.is_none() {
                tx.execute(
                    "UPDATE ozmaqueue SET ready=?,expires_ns=? WHERE channel=? AND id=?",
                    params![due.unwrap_or(now), expires, channel, id],
                )
                .map_err(|_| 503u16)?;
            }
            json!({})
        }
        _ => return Err(400),
    };
    tx.commit().map_err(|_| 503u16)?;
    Ok(result)
}
fn required_string<'a>(a: &'a Value, k: &str) -> Result<&'a str, u16> {
    a.get(k)
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty() && s.len() <= 255 && !s.as_bytes().contains(&0))
        .ok_or(400)
}
fn optional_positive(a: &Value, k: &str) -> Result<Option<i64>, u16> {
    match a.get(k) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => v.as_i64().filter(|n| *n > 0).map(Some).ok_or(400),
    }
}
fn optional_nonnegative(a: &Value, k: &str) -> Result<Option<i64>, u16> {
    match a.get(k) {
        None | Some(Value::Null) => Ok(None),
        Some(v) => v.as_i64().filter(|n| *n >= 0).map(Some).ok_or(400),
    }
}
