use rusqlite::Connection;
use serde_json::{json, Value};

pub fn migrate(db: &mut Connection) -> rusqlite::Result<()> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS ozma_reports(id TEXT PRIMARY KEY,route TEXT,generation INTEGER,text TEXT,interval_ns INTEGER,anchor_ns INTEGER,next_ns INTEGER,paused INTEGER DEFAULT 0,cancelled INTEGER DEFAULT 0,last_id TEXT); CREATE INDEX IF NOT EXISTS ozma_reports_due ON ozma_reports(paused,cancelled,next_ns,id);")
}

pub fn dispatch(db: &mut Connection, op: &str, args: &Value) -> Result<Value, u16> {
    if op == "report-create" {
        let id = args
            .get("id")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty() && s.len() <= 128 && !s.contains('\0'))
            .ok_or(400u16)?;
        let route = args.get("route").and_then(Value::as_str).ok_or(400u16)?;
        let generation = args
            .get("generation")
            .and_then(Value::as_i64)
            .filter(|n| *n > 0)
            .ok_or(400u16)?;
        let text = args
            .get("text")
            .and_then(Value::as_str)
            .filter(|s| s.len() <= 60000)
            .ok_or(400u16)?;
        let interval = args
            .get("interval_ns")
            .and_then(Value::as_i64)
            .filter(|n| *n > 0)
            .ok_or(400u16)?;
        let start = match args.get("start_ns") {
            Some(v) => v.as_i64().ok_or(400u16)?,
            None => crate::worker::now()?,
        };
        let tx = db
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|_| 503u16)?;
        crate::admission::route_check(&tx, route, generation)?;
        if start < 0 || start.checked_add(interval).is_none() {
            return Err(400);
        }
        if tx.execute("INSERT INTO ozma_reports(id,route,generation,text,interval_ns,anchor_ns,next_ns) VALUES(?1,?2,?3,?4,?5,?6,?6) ON CONFLICT(id) DO NOTHING", rusqlite::params![id,route,generation,text,interval,start]).map_err(|_|503u16)? != 1 {return Err(409);}
        tx.commit().map_err(|_| 503u16)?;
        return Ok(json!({"id":id}));
    }
    if ["report-pause", "report-resume", "report-cancel"].contains(&op) {
        let id = args.get("id").and_then(Value::as_str).ok_or(400u16)?;
        let sql = match op {
            "report-pause" => "UPDATE ozma_reports SET paused=1 WHERE id=?1",
            "report-resume" => "UPDATE ozma_reports SET paused=0 WHERE id=?1 AND cancelled=0",
            _ => "UPDATE ozma_reports SET cancelled=1 WHERE id=?1",
        };
        let n = db.execute(sql, [id]).map_err(|_| 503u16)?;
        return if n == 1 {
            Ok(json!({"id":id}))
        } else {
            Err(404)
        };
    }
    if op != "activate" {
        return Err(400);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now()?;
    let mut stmt=tx.prepare("SELECT p.id,p.route,p.generation,p.text,p.interval_ns,p.anchor_ns,p.next_ns,p.last_id FROM ozma_reports p JOIN ozma_action_routes r ON r.route=p.route AND r.generation=p.generation AND r.enabled=1 WHERE p.paused=0 AND p.cancelled=0 AND p.next_ns<=?1 ORDER BY p.next_ns,p.id LIMIT 32").map_err(|_|503u16)?;
    let rows = stmt
        .query_map([now], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, i64>(2)?,
                r.get::<_, String>(3)?,
                r.get::<_, i64>(4)?,
                r.get::<_, i64>(5)?,
                r.get::<_, i64>(6)?,
                r.get::<_, Option<String>>(7)?,
            ))
        })
        .map_err(|_| 503u16)?
        .collect::<rusqlite::Result<Vec<_>>>()
        .map_err(|_| 503u16)?;
    drop(stmt);
    let mut enqueued = 0;
    for (id, route, generation, text, interval, anchor, _, last) in rows {
        if interval <= 0 || anchor < 0 || anchor > now {
            return Err(503);
        }
        crate::admission::route_check(&tx, &route, generation)?;
        let tick = (now - anchor) / interval;
        let next_tick = (tick + 1)
            .checked_mul(interval)
            .and_then(|x| anchor.checked_add(x));
        tx.execute(
            "UPDATE ozma_reports SET next_ns=?1 WHERE id=?2",
            rusqlite::params![next_tick, id],
        )
        .map_err(|_| 503u16)?;
        if let Some(prev) = last {
            let busy:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM ozma_actions WHERE action_id=?1 AND state IN ('ready','claimed','running','cancel_requested','uncertain')) OR EXISTS(SELECT 1 FROM ozmaqueue WHERE channel=?2 AND id=?1 AND status IN ('ready','leased','running'))",[prev,format!("actions:{route}")],|r|r.get(0)).map_err(|_|503u16)?;
            if busy {
                continue;
            }
        }
        let action_id = format!("report-{}", crate::schedule::occurrence_id(&id, tick));
        let bytes=crate::admission::canonical(&json!({"version":1,"action_id":action_id,"route":route,"generation":generation,"payload":{"text":text}}))?.into_bytes();
        if !crate::try_enqueue(&tx, &format!("actions:{route}"), &action_id, &bytes, now)? {
            continue;
        }
        tx.execute(
            "UPDATE ozma_reports SET last_id=?1 WHERE id=?2",
            rusqlite::params![action_id, id],
        )
        .map_err(|_| 503u16)?;
        enqueued += 1;
    }
    // A previous process may have stopped after enqueue or after admission.
    // Resume pending work even when the next occurrence is still far away.
    let routes = {
        let mut pending = tx.prepare("SELECT p.route,p.generation FROM ozma_reports p
          JOIN ozma_action_routes r ON r.route=p.route AND r.generation=p.generation AND r.enabled=1
          LEFT JOIN ozmaqueue q ON q.channel='actions:'||p.route AND q.id=p.last_id
          LEFT JOIN ozmaqueue_controls c ON c.channel='actions:'||p.route
          LEFT JOIN ozma_actions a ON a.action_id=p.last_id
          WHERE p.paused=0 AND p.cancelled=0 AND coalesce(c.paused,0)=0 AND
           (a.state='ready' OR (q.status IN ('ready','leased','running') AND q.ready<=? AND q.paused=0))
          ORDER BY p.next_ns,p.id LIMIT 32").map_err(|_|503u16)?;
        let rows = pending
            .query_map([now], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))
            .map_err(|_| 503u16)?;
        rows.collect::<rusqlite::Result<Vec<_>>>()
            .map_err(|_| 503u16)?
    };
    tx.commit().map_err(|_| 503u16)?;
    let mut finished = 0;
    for (route, generation) in routes {
        if !crate::pump::once(db, &json!({"route":route,"generation":generation}))?.is_null() {
            finished += 1;
        }
    }
    Ok(json!({"enqueued":enqueued,"finished":finished}))
}
