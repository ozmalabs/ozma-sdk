use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use std::{
    fs::File,
    io::Read,
    time::{SystemTime, UNIX_EPOCH},
};

pub(crate) fn now() -> Result<i64, u16> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| i64::try_from(d.as_nanos()).map_err(|_| 503u16))
        .unwrap_or(Err(503))
}
fn token() -> Result<String, u16> {
    let mut b = [0u8; 24];
    File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut b))
        .map_err(|_| 503u16)?;
    Ok(b.iter().map(|x| format!("{x:02x}")).collect())
}
fn valid(s: &str) -> bool {
    !s.is_empty() && s.len() <= 255 && !s.as_bytes().contains(&0)
}
type ClaimRow = (String, Vec<u8>, i64, i64, Option<i64>, Option<String>);

pub fn claim(
    db: &mut Connection,
    channel: &str,
    seconds: i64,
    max_attempts: i64,
) -> Result<Value, u16> {
    if !valid(channel) || !(1..=86400).contains(&seconds) || !(1..=1000).contains(&max_attempts) {
        return Err(400);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let db = &tx;
    let n = now()?;
    let r: Result<Value, u16> = (|| {
        let (paused, manual): (i64, i64) = db
            .query_row(
                "SELECT paused,manual FROM ozmaqueue_controls WHERE channel=?1",
                [channel],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .map_err(|_| 503u16)?
            .unwrap_or((0, 0));
        let p: Option<(String, Option<i64>)> = db
            .query_row(
                "SELECT state,slots FROM ozmaqueue_policy WHERE channel=?1",
                [channel],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .map_err(|_| 503u16)?;
        if p.as_ref().is_some_and(|x| x.0 == "retired") {
            return Ok(Value::Null);
        }
        db.execute("UPDATE ozmaqueue SET status='expired',body=NULL,checkpoint=NULL,token=NULL WHERE channel=?1 AND expires_ns<=?2 AND expires_ns IS NOT NULL AND status IN ('ready','leased','running')",(channel,n)).map_err(|_|503u16)?;
        if paused != 0 {
            return Ok(Value::Null);
        }
        if let Some(Some(slots)) = p.as_ref().map(|x| x.1) {
            let c:i64=db.query_row("SELECT count(*) FROM ozmaqueue WHERE channel=?1 AND status IN ('leased','running') AND ready>?2",(channel,n),|r|r.get(0)).map_err(|_|503u16)?;
            if c >= slots {
                return Ok(Value::Null);
            }
        }
        db.execute("UPDATE ozmaqueue SET status='dead',token=NULL WHERE channel=?1 AND status IN ('leased','running') AND ready<=?2 AND attempts>=?3",(channel,n,max_attempts)).map_err(|_|503u16)?;
        let order = if manual != 0 {
            "coalesce(position,seq)"
        } else {
            "ready,seq"
        };
        let sql=format!("SELECT id,body,attempts,completed,total,checkpoint FROM ozmaqueue WHERE channel=?1 AND paused=0 AND status IN ('ready','leased','running') AND ready<=?2 ORDER BY {order} LIMIT 1");
        let row: Option<ClaimRow> = db
            .query_row(&sql, (channel, n), |r| {
                Ok((
                    r.get(0)?,
                    r.get(1)?,
                    r.get(2)?,
                    r.get(3)?,
                    r.get(4)?,
                    r.get(5)?,
                ))
            })
            .optional()
            .map_err(|_| 503u16)?;
        if let Some((id, body, a, c, t, cp)) = row {
            if body.len() > 1_048_576 {
                return Err(413);
            }
            let tok = token()?;
            db.execute("UPDATE ozmaqueue SET status='leased',ready=?1,token=?2,attempts=attempts+1,yield_requested=0 WHERE channel=?3 AND id=?4",(n.saturating_add(seconds.saturating_mul(1_000_000_000)),&tok,channel,&id)).map_err(|_|503u16)?;
            Ok(
                json!({"channel":channel,"id":id,"body":body,"token":tok,"attempts":a+1,"completed":c,"total":t,"checkpoint":cp.map(|s|serde_json::from_str::<Value>(&s)).transpose().map_err(|_|503u16)?}),
            )
        } else {
            Ok(Value::Null)
        }
    })();
    let v = r?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(v)
}

pub fn progress(
    db: &mut Connection,
    channel: &str,
    id: &str,
    token: &str,
    args: &Value,
) -> Result<Value, u16> {
    let completed = args.get("completed").and_then(Value::as_i64);
    let total = args.get("total").and_then(Value::as_i64);
    let seconds_value = match args.get("seconds") {
        None => 30,
        Some(v) => v.as_i64().ok_or(400u16)?,
    };
    if !valid(channel)
        || !valid(id)
        || completed.is_none_or(|x| x < 0)
        || !(1..=86400).contains(&seconds_value)
        || args
            .get("total")
            .is_some_and(|v| !v.is_null() && total.is_none())
    {
        return Err(400);
    }
    let c = completed.unwrap();
    if total.is_some_and(|t| t < c) {
        return Err(400);
    }
    let checkpoint = args.get("checkpoint");
    let encoded = if let Some(v) = checkpoint {
        serde_json::to_string(v).map_err(|_| 400u16)?
    } else {
        String::new()
    };
    if encoded.len() > 65536 {
        return Err(400);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let db = &tx;
    let r: Result<Value, u16> = (|| {
        let n = now()?;
        let row:Option<(i64,i64,Option<i64>,i64)>=db.query_row("SELECT paused,completed,total,yield_requested FROM ozmaqueue WHERE channel=?1 AND id=?2 AND token=?3 AND ready>?4 AND (expires_ns IS NULL OR expires_ns>?4) AND status IN ('leased','running')",(channel,id,token,n),|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional().map_err(|_|503u16)?;
        let (held, prior, known, yielded) = row.ok_or(409u16)?;
        if c < prior || known.is_some_and(|k| c > k || total.is_some_and(|t| t != k)) {
            return Err(400);
        }
        let paused: i64 = db
            .query_row(
                "SELECT paused FROM ozmaqueue_controls WHERE channel=?1",
                [channel],
                |r| r.get(0),
            )
            .optional()
            .map_err(|_| 503u16)?
            .unwrap_or(0);
        let stop = held != 0 || yielded != 0 || paused != 0;
        db.execute("UPDATE ozmaqueue SET status=?1,completed=?2,total=coalesce(total,?3),checkpoint=coalesce(?4,checkpoint),ready=?5,token=?6,attempts=attempts-?7,yield_requested=0 WHERE channel=?8 AND id=?9",rusqlite::params![if stop{"ready"}else{"running"},c,total,if encoded.is_empty(){None}else{Some(encoded)},if stop{n}else{n.saturating_add(seconds_value*1_000_000_000)},if stop{None}else{Some(token)},stop as i64,channel,id]).map_err(|_|503u16)?;
        Ok(json!({"running":!stop}))
    })();
    let v = r?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(v)
}

pub fn settle(
    db: &mut Connection,
    channel: &str,
    id: &str,
    token: &str,
    success: bool,
    delay: i64,
    max_attempts: i64,
) -> Result<Value, u16> {
    if !valid(channel)
        || !valid(id)
        || !(0..=86400).contains(&delay)
        || !(1..=1000).contains(&max_attempts)
    {
        return Err(400);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let db = &tx;
    let r: Result<Value, u16> = (|| {
        let n = now()?;
        let changed=db.execute("UPDATE ozmaqueue SET token=NULL,yield_requested=0,ready=?1,body=CASE WHEN ?2 THEN NULL ELSE body END,checkpoint=CASE WHEN ?2 THEN NULL ELSE checkpoint END,status=CASE WHEN ?2 THEN 'done' WHEN attempts>=?3 THEN 'dead' ELSE 'ready' END WHERE channel=?4 AND id=?5 AND status IN ('leased','running') AND token=?6 AND ready>?7 AND (expires_ns IS NULL OR expires_ns>?7) AND (?2=0 OR total IS NULL OR total=completed)",rusqlite::params![n.saturating_add(delay*1_000_000_000),success,max_attempts,channel,id,token,n]).map_err(|_|503u16)?;
        if changed != 1 {
            return Err(409);
        }
        Ok(json!({}))
    })();
    let v = r?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(v)
}
