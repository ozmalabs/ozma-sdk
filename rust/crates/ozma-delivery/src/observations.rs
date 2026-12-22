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

pub fn read(db: &Connection, user: &str, app: &str, pin: &str, b: &Value) -> Result<Value, u16> {
    let mut result = json!({"id":b["id"],"label":b["label"],"source":b["source"],"type":"quantity","measure":b["measure"],"provider":"publisher","version":0,"value":null});
    if db.table_exists(None, "observations").map_err(|_| 503u16)? {
        let row=db.query_row("SELECT version,value,stamp,quality FROM observations WHERE name=? AND workspace=? AND binding=? AND pin=? AND version>0",(user,app,b["id"].as_str().ok_or(502u16)?,pin),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,String>(1)?,r.get::<_,u64>(2)?,r.get::<_,String>(3)?))).optional().map_err(|_|503u16)?;
        if let Some((version, value, stamp, quality)) = row {
            result["version"] = json!(version);
            if let Some(end) = expiry(&b["measure"], stamp, &json!(quality)) {
                result["value"] = json!(value);
                result["quality"] = json!(quality);
                result["observedAtMs"] = json!(stamp);
                result["expiresAtMs"] = json!(end);
            }
        }
    }
    Ok(result)
}
