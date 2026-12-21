use rusqlite::{params, Connection};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

pub fn occurrence_id(id: &str, tick: i64) -> String {
    format!("schedule-{}-{tick}", hex(&Sha256::digest(id.as_bytes())))
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn bad<T>() -> Result<T, u16> {
    Err(400)
}

pub fn migrate(db: &mut Connection) -> rusqlite::Result<()> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS ozma_schedules(id TEXT PRIMARY KEY,channel TEXT NOT NULL,body BLOB NOT NULL,interval_ns INTEGER NOT NULL,anchor_ns INTEGER NOT NULL,grace_ns INTEGER NOT NULL,single_flight INTEGER NOT NULL,paused INTEGER NOT NULL DEFAULT 0,cancelled INTEGER NOT NULL DEFAULT 0,next_ns INTEGER); CREATE TABLE IF NOT EXISTS ozma_schedule_ticks(schedule_id TEXT NOT NULL,tick INTEGER NOT NULL,PRIMARY KEY(schedule_id,tick));")?;
    let mut stmt = db.prepare("PRAGMA table_info(ozma_schedules)")?;
    let cols = stmt
        .query_map([], |r| r.get::<_, String>(1))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    drop(stmt);
    if !cols.iter().any(|c| c == "next_ns") {
        db.execute("ALTER TABLE ozma_schedules ADD COLUMN next_ns INTEGER", [])?;
    }
    db.execute_batch("UPDATE ozma_schedules SET next_ns=anchor_ns WHERE next_ns IS NULL; CREATE INDEX IF NOT EXISTS ozma_schedule_due ON ozma_schedules(cancelled,paused,next_ns,id);")
}
pub fn dispatch(db: &mut Connection, op: &str, args: &Value) -> Result<Value, u16> {
    match op {
        "create" => {
            let id = args.get("id").and_then(Value::as_str).ok_or(400u16)?;
            let channel = args.get("channel").and_then(Value::as_str).ok_or(400u16)?;
            let interval = args
                .get("interval_ns")
                .and_then(Value::as_i64)
                .ok_or(400u16)?;
            if interval <= 0 {
                return bad();
            }
            let start = match args.get("start_ns") {
                None => crate::worker::now()?,
                Some(v) => v.as_i64().ok_or(400u16)?,
            };
            let grace = match args.get("grace_ns") {
                None => interval - 1,
                Some(v) => v.as_i64().ok_or(400u16)?,
            };
            let single = match args.get("single_flight") {
                None => true,
                Some(v) => v.as_bool().ok_or(400u16)?,
            };
            let arr = args.get("body").and_then(Value::as_array).ok_or(400u16)?;
            let mut body = Vec::new();
            for x in arr {
                body.push(u8::try_from(x.as_u64().ok_or(400u16)?).map_err(|_| 400u16)?);
            }
            if id.is_empty()
                || id.len() > 255
                || id.as_bytes().contains(&0)
                || channel.is_empty()
                || channel.len() > 255
                || channel.as_bytes().contains(&0)
                || start.checked_add(interval).is_none()
                || grace < 0
                || body.len() > 1_048_576
            {
                return bad();
            }
            let tx = db
                .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
                .map_err(|_| 503u16)?;
            let n=tx.execute("INSERT INTO ozma_schedules(id,channel,body,interval_ns,anchor_ns,grace_ns,single_flight,next_ns) VALUES(?1,?2,?3,?4,?5,?6,?7,?5) ON CONFLICT(id) DO NOTHING",params![id,channel,body,interval,start,grace,single as i64]).map_err(|_|503u16)?;
            if n == 0 {
                return Err(409);
            }
            tx.commit().map_err(|_| 503u16)?;
            Ok(json!({"id":id}))
        }
        "pause" | "resume" | "cancel" => {
            let id = args.get("id").and_then(Value::as_str).ok_or(400u16)?;
            let field = if op == "cancel" {
                "cancelled"
            } else {
                "paused"
            };
            let value = if op == "resume" { 0 } else { 1 };
            let tx = db
                .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
                .map_err(|_| 503u16)?;
            let n = tx
                .execute(
                    &format!("UPDATE ozma_schedules SET {field}=?1 WHERE id=?2"),
                    (value, id),
                )
                .map_err(|_| 503u16)?;
            if n != 1 {
                return Err(409);
            }
            tx.commit().map_err(|_| 503u16)?;
            Ok(json!({}))
        }
        "tick" => tick(db, args),
        _ => bad(),
    }
}
fn tick(db: &mut Connection, args: &Value) -> Result<Value, u16> {
    let limit = match args.get("limit") {
        None => 100,
        Some(v) => v.as_u64().ok_or(400u16)?,
    };
    if !(1..=10000).contains(&limit) {
        return bad();
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now()?;
    let result = (|| {
        let rows = {
            let mut s=tx.prepare("SELECT id,channel,interval_ns,anchor_ns,grace_ns,single_flight,next_ns FROM ozma_schedules WHERE paused=0 AND cancelled=0 AND next_ns<=?1 ORDER BY next_ns,id LIMIT ?2").map_err(|_|503u16)?;
            let mapped = s
                .query_map((now, limit as i64), |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, i64>(2)?,
                        r.get::<_, i64>(3)?,
                        r.get::<_, i64>(4)?,
                        r.get::<_, i64>(5)?,
                        r.get::<_, i64>(6)?,
                    ))
                })
                .map_err(|_| 503u16)?;
            mapped
                .collect::<rusqlite::Result<Vec<_>>>()
                .map_err(|_| 503u16)?
        };
        let (mut enqueued, mut skipped) = (0, 0);
        for (id, ch, int, anchor, grace, single, _) in rows {
            if int <= 0 {
                return Err(503);
            }
            let latest = (now as i128 - anchor as i128) / (int as i128);
            if latest < 0 {
                continue;
            }
            // A pre-epoch anchor can exhaust the signed tick counter before the deadline.
            let Ok(t) = i64::try_from(latest) else {
                tx.execute("UPDATE ozma_schedules SET cancelled=1 WHERE id=?1", [&id])
                    .map_err(|_| 503u16)?;
                skipped += 1;
                continue;
            };
            let due = anchor as i128 + latest * int as i128;
            // A final representable occurrence must not block other schedules.
            let next = i64::try_from(due + int as i128).ok();
            tx.execute(
                "UPDATE ozma_schedules SET next_ns=coalesce(?1,next_ns),cancelled=(?1 IS NULL) WHERE id=?2",
                (next, &id),
            )
            .map_err(|_| 503u16)?;
            if now as i128 - due > grace as i128 {
                skipped += 1;
                continue;
            }
            if single != 0 {
                let p: Option<i64> = tx
                    .query_row(
                        "SELECT MAX(tick) FROM ozma_schedule_ticks WHERE schedule_id=?1",
                        [&id],
                        |r| r.get(0),
                    )
                    .map_err(|_| 503u16)?;
                if let Some(p) = p {
                    let active:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM ozmaqueue WHERE channel=?1 AND id=?2 AND status IN ('ready','leased','running'))",(&ch,occurrence_id(&id,p)),|r|r.get(0)).map_err(|_|503u16)?;
                    if active {
                        skipped += 1;
                        continue;
                    }
                }
            }
            let exists:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM ozma_schedule_ticks WHERE schedule_id=?1 AND tick=?2)",(&id,t),|r|r.get(0)).map_err(|_|503u16)?;
            if exists {
                skipped += 1;
                continue;
            }
            let body: Vec<u8> = tx
                .query_row("SELECT body FROM ozma_schedules WHERE id=?1", [&id], |r| {
                    r.get(0)
                })
                .map_err(|_| 503u16)?;
            match crate::try_enqueue(&tx, &ch, &occurrence_id(&id, t), &body, now) {
                Ok(true) => {
                    tx.execute("INSERT INTO ozma_schedule_ticks VALUES(?1,?2)", (&id, t))
                        .map_err(|_| 503u16)?;
                    enqueued += 1
                }
                Ok(false) => skipped += 1,
                Err(e) => return Err(e),
            }
        }
        Ok(json!({"enqueued":enqueued,"skipped":skipped}))
    })();
    match result {
        Ok(v) => {
            tx.commit().map_err(|_| 503u16)?;
            Ok(v)
        }
        Err(e) => Err(e),
    }
}
