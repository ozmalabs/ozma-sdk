//! Publish-only tokens select the destination; callers cannot supply a route.
use crate::api::{expiry, json_reply, valid_amount, Reply};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};

pub fn publish(db: &mut Connection, digest: &str, body: &[u8]) -> Result<Reply, u16> {
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let (raw,previous,version,user,source):(String,u64,u64,String,String)=tx.query_row("SELECT measure,stamp,version,name,source_app FROM observations o
        WHERE digest=? AND expires>unixepoch() AND 3=(SELECT count(*) FROM grants g JOIN apps a ON a.id=g.app
        WHERE g.name=o.name AND a.pin=o.pin AND g.capability=a.kind AND ((a.id=o.workspace AND a.kind='workspace')
        OR (a.id IN(o.source_app,o.target_app) AND a.kind='document')))",[digest],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).map_err(|_|403u16)?;
    let m: Value = serde_json::from_str(&raw).map_err(|_| 503u16)?;
    let sample: Value = serde_json::from_slice(body).map_err(|_| 400u16)?;
    let stamp = sample["observedAtMs"].as_u64().ok_or(400u16)?;
    let value = sample["value"].as_str().ok_or(400u16)?;
    let quality = sample["quality"].as_str().ok_or(400u16)?;
    if sample.as_object().ok_or(400u16)?.len() != 4
        || sample["publisher"] != m["publisher"]
        || !valid_amount(value, &m)
        || expiry(&m, stamp, &sample["quality"]).is_none()
    {
        return Err(400);
    }
    if stamp <= previous {
        return Err(409);
    }
    tx.execute(
        "UPDATE observations SET value=?,stamp=?,quality=?,version=version+1 WHERE digest=?",
        (value, stamp, quality, digest),
    )
    .map_err(|_| 503u16)?;
    tx.commit().map_err(|_| 503u16)?;
    let _ = crate::SAVES.send((user, source));
    Ok(json_reply(200, json!({"version":version+1})))
}

fn aggregate(values: &[i128], m: &Value) -> Option<String> {
    let n = values.len() as i128;
    if n == 0 {
        return None;
    }
    let result = match m["statistic"].as_str()? {
        "minimum" => *values.iter().min()?,
        "maximum" => *values.iter().max()?,
        "mean" => {
            // A full sum of 256 signed 38-digit values could overflow i128.
            let mut q = 0i128;
            let mut r = 0i128;
            for v in values {
                q = q.checked_add(v.div_euclid(n))?;
                r += v.rem_euclid(n);
            }
            q = q.checked_add(r / n)?;
            r %= n;
            q + i128::from(2 * r > n || (2 * r == n && q % 2 != 0))
        }
        _ => return None,
    };
    let scale = m["scale"].as_u64()? as usize;
    if scale > 37 {
        return None;
    }
    let mut digits = format!("{:0width$}", result.unsigned_abs(), width = scale + 1);
    if scale > 0 {
        digits.insert(digits.len() - scale, '.');
    }
    if result < 0 {
        digits.insert(0, '-');
    }
    Some(digits)
}

pub fn read(db: &Connection, user: &str, app: &str, pin: &str, b: &Value) -> Result<Value, u16> {
    let mut result = json!({"id":b["id"],"label":b["label"],"source":b["source"],"type":"quantity","measure":b["measure"],"provider":"publisher","version":0,"value":null});
    if db.table_exists(None, "observations").map_err(|_| 503u16)? {
        let input = b.get("input").unwrap_or(&b["id"]).as_str().ok_or(502u16)?;
        let row=db.query_row("SELECT version,value,stamp,quality FROM observations WHERE name=? AND workspace=? AND binding=? AND pin=? AND version>0",(user,app,input,pin),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,String>(1)?,r.get::<_,u64>(2)?,r.get::<_,String>(3)?))).optional().map_err(|_|503u16)?;
        if let Some((version, value, stamp, quality)) = row {
            result["version"] = json!(version);
            if let Some(end) = expiry(&b["measure"], stamp, &json!(quality)) {
                let value = if b.get("input").is_some() {
                    let Some(limit @ 2..=256) = b["measure"]["retention"].as_u64() else {
                        return Err(502);
                    };
                    let mut stmt=db.prepare("SELECT value FROM observation_history WHERE name=? AND workspace=? AND binding=? AND pin=? ORDER BY version DESC LIMIT ?").map_err(|_|503u16)?;
                    let rows = stmt
                        .query_map((user, app, input, pin, limit), |r| r.get::<_, String>(0))
                        .map_err(|_| 503u16)?;
                    let mut values = Vec::with_capacity(limit as usize);
                    for row in rows {
                        let text = row.map_err(|_| 503u16)?;
                        if !valid_amount(&text, &b["measure"]) {
                            return Err(502);
                        }
                        values.push(text.replace('.', "").parse::<i128>().map_err(|_| 502u16)?);
                    }
                    if values.len() != limit as usize {
                        return Ok(result);
                    }
                    aggregate(&values, &b["measure"]).ok_or(502u16)?
                } else {
                    value
                };
                result["value"] = json!(value);
                result["quality"] = json!(quality);
                result["observedAtMs"] = json!(stamp);
                result["expiresAtMs"] = json!(end);
            }
        }
    }
    Ok(result)
}
