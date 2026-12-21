use rusqlite::{params, OptionalExtension};
use serde_json::{json, Value};

fn bad<T>() -> Result<T, u16> {
    Err(400)
}
fn name(v: &Value) -> Option<&str> {
    let s = v.as_str()?;
    (!s.is_empty() && s.len() <= 255 && !s.as_bytes().contains(&0)).then_some(s)
}
fn arr(v: &Value) -> Option<Vec<String>> {
    let a = v.as_array()?;
    if a.len() > 4096 {
        return None;
    }
    let mut out = Vec::with_capacity(a.len());
    for x in a {
        let s = name(x)?;
        out.push(s.to_owned());
    }
    Some(out)
}

pub fn control(
    db: &mut rusqlite::Connection,
    channel: &str,
    op: &str,
    args: &Value,
) -> Result<Value, u16> {
    if channel.is_empty() || channel.len() > 255 || channel.as_bytes().contains(&0) {
        return bad();
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now()?;
    let result = (|| -> Result<Value, u16> {
        match op {
            "pause" | "resume" => {
                let id = match args.get("id") {
                    None => None,
                    Some(v) => Some(name(v).ok_or(400u16)?),
                };
                let flag = if op == "pause" { 1 } else { 0 };
                if let Some(id) = id {
                    let n=tx.execute("UPDATE ozmaqueue SET paused=?1 WHERE channel=?2 AND id=?3 AND status IN ('ready','leased','running')",params![flag,channel,id]).map_err(|_|503u16)?;
                    if n != 1 {
                        return Err(409);
                    }
                } else {
                    tx.execute("INSERT INTO ozmaqueue_controls(channel,paused) VALUES(?1,?2) ON CONFLICT(channel) DO UPDATE SET paused=excluded.paused",params![channel,flag]).map_err(|_|503u16)?;
                }
            }
            "cancel" => {
                let id = name(args.get("id").ok_or(400u16)?).ok_or(400u16)?;
                let n=tx.execute("UPDATE ozmaqueue SET status='cancelled',body=NULL,checkpoint=NULL,token=NULL WHERE channel=?1 AND id=?2 AND status IN ('ready','leased','running')",params![channel,id]).map_err(|_|503u16)?;
                if n != 1 {
                    return Err(409);
                }
                tx.execute("INSERT INTO ozmaqueue_audit(channel,message_id,at,actor,outcome) VALUES(?1,?2,?3,'local','cancelled')",params![channel,id,now]).map_err(|_|503u16)?;
            }
            "reorder" => {
                let order = arr(args.get("order").ok_or(400u16)?).ok_or(400u16)?;
                let expected = arr(args.get("expected").ok_or(400u16)?).ok_or(400u16)?;
                let interrupt = match args.get("interrupt") {
                    None => false,
                    Some(v) => v.as_bool().ok_or(400u16)?,
                };
                if order.len() != expected.len()
                    || order.iter().collect::<std::collections::HashSet<_>>().len() != order.len()
                    || order.iter().collect::<std::collections::HashSet<_>>()
                        != expected.iter().collect()
                {
                    return Err(400);
                }
                tx.execute("UPDATE ozmaqueue SET status='expired',body=NULL,checkpoint=NULL,token=NULL WHERE channel=?1 AND expires_ns IS NOT NULL AND expires_ns<=?2 AND status IN ('ready','leased','running')",params![channel,now]).map_err(|_|503u16)?;
                let manual: i64 = tx
                    .query_row(
                        "SELECT manual FROM ozmaqueue_controls WHERE channel=?1",
                        [channel],
                        |r| r.get(0),
                    )
                    .optional()
                    .map_err(|_| 503u16)?
                    .unwrap_or(0);
                let scope = if interrupt {
                    "status IN ('ready','leased','running')"
                } else {
                    "status='ready'"
                };
                let sort = if manual != 0 {
                    "coalesce(position,seq)"
                } else {
                    "status='ready',ready,seq"
                };
                let sql=format!("SELECT id,coalesce(position,seq),status,paused,ready,attempts FROM ozmaqueue WHERE channel=?1 AND {scope} ORDER BY {sort} LIMIT 4097");
                let mut st = tx.prepare(&sql).map_err(|_| 503u16)?;
                let rows = st
                    .query_map([channel], |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, i64>(1)?,
                            r.get::<_, String>(2)?,
                            r.get::<_, i64>(3)?,
                            r.get::<_, i64>(4)?,
                            r.get::<_, i64>(5)?,
                        ))
                    })
                    .map_err(|_| 503u16)?
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(|_| 503u16)?;
                if rows.len() > 4096 || rows.iter().map(|r| &r.0).ne(expected.iter()) {
                    return Err(409);
                }
                let mut requested = Vec::new();
                if interrupt {
                    let current = crate::worker::now()?;
                    let by_id = rows
                        .iter()
                        .map(|r| (&r.0, r))
                        .collect::<std::collections::HashMap<_, _>>();
                    let active = rows
                        .iter()
                        .filter(|r| {
                            (r.2 == "leased" || r.2 == "running") && r.4 > current && r.3 == 0
                        })
                        .map(|r| r.0.clone())
                        .collect::<std::collections::HashSet<_>>();
                    let mut eligible = Vec::new();
                    for id in &order {
                        if let Some(r) = by_id.get(id) {
                            if active.contains(id)
                                || (r.3 == 0
                                    && r.4 <= current
                                    && (r.2 == "ready"
                                        || ((r.2 == "leased" || r.2 == "running") && r.5 < 5)))
                            {
                                eligible.push(id)
                            }
                        }
                    }
                    requested = eligible
                        .into_iter()
                        .skip(active.len())
                        .filter(|id| active.contains(*id))
                        .cloned()
                        .collect();
                    tx.execute("UPDATE ozmaqueue SET yield_requested=0 WHERE channel=?1 AND yield_requested=1",[channel]).map_err(|_|503u16)?;
                    for id in &requested {
                        tx.execute(
                            "UPDATE ozmaqueue SET yield_requested=1 WHERE channel=?1 AND id=?2",
                            params![channel, id],
                        )
                        .map_err(|_| 503u16)?;
                    }
                }
                drop(st);
                let mut positions = rows.iter().map(|r| r.1).collect::<Vec<_>>();
                positions.sort_unstable();
                for (id, pos) in order.iter().zip(positions) {
                    tx.execute(
                        "UPDATE ozmaqueue SET position=?1 WHERE channel=?2 AND id=?3",
                        params![pos, channel, id],
                    )
                    .map_err(|_| 503u16)?;
                }
                tx.execute("INSERT INTO ozmaqueue_controls(channel,manual) VALUES(?1,1) ON CONFLICT(channel) DO UPDATE SET manual=1",[channel]).map_err(|_|503u16)?;
                return Ok(json!({"requested":requested}));
            }
            _ => return Err(400),
        }
        Ok(json!({}))
    })();
    match result {
        Ok(v) => {
            tx.commit().map_err(|_| 503u16)?;
            Ok(v)
        }
        Err(e) => {
            drop(tx);
            Err(e)
        }
    }
}
