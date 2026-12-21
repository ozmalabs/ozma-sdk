use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs::File, io::Read};

fn token() -> Option<String> {
    let mut b = [0u8; 24];
    File::open("/dev/urandom").ok()?.read_exact(&mut b).ok()?;
    Some(b.iter().map(|x| format!("{x:02x}")).collect())
}
fn id(args: &Value) -> Result<&str, u16> {
    args.get("action_id")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .ok_or(400u16)
}
fn secs(args: &Value) -> Result<i64, u16> {
    let n = match args.get("seconds") {
        None => 30,
        Some(v) => v.as_i64().ok_or(400u16)?,
    };
    if (1..=86400).contains(&n) {
        Ok(n)
    } else {
        Err(400u16)
    }
}
fn lease_fields(args: &Value) -> Result<(&str, &str, &str), u16> {
    Ok((
        id(args)?,
        args.get("token").and_then(Value::as_str).ok_or(400u16)?,
        args.get("route").and_then(Value::as_str).ok_or(400u16)?,
    ))
}
pub fn dispatch(db: &mut Connection, op: &str, args: &Value) -> Result<Value, u16> {
    if op == "execute" {
        return execute(db, args);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let out: Result<Value, u16> = (|| match op {
        "start" => {
            let a = id(args)?;
            let n = secs(args)?;
            let now = crate::worker::now()?;
            let r: Option<(String,i64,String,i64,i64)> = tx.query_row("SELECT a.route,a.generation,a.envelope,r.generation,r.enabled FROM ozma_actions a JOIN ozma_action_routes r USING(route) WHERE a.action_id=? AND a.state='ready' AND r.operation='text.report' AND r.version='1' AND r.package='builtin:text.report:1' AND r.capability='report'",[a],|x|Ok((x.get(0)?,x.get(1)?,x.get(2)?,x.get(3)?,x.get(4)?))).optional().map_err(|_|503u16)?;
            let Some((route, g, env, rg, en)) = r else {
                return Ok(Value::Null);
            };
            let v: Value = serde_json::from_str(&env).map_err(|_| 409u16)?;
            if g != rg
                || en != 1
                || v.get("due")
                    .is_some_and(|x| x.as_i64().is_none_or(|t| t > now))
                || v.get("expires")
                    .is_some_and(|x| x.as_i64().is_none_or(|t| t <= now))
            {
                return Ok(Value::Null);
            }
            let Some(t) = token() else { return Err(503u16) };
            let e = now + n * 1_000_000_000;
            tx.execute("UPDATE ozma_actions SET state='claimed',token=?,expires=? WHERE action_id=? AND state='ready'",params![t,e,a]).map_err(|_|503u16)?;
            Ok(json!({"action_id":a,"route":route,"token":t,"expires":e}))
        }
        "renew" => {
            let (a, t, r) = lease_fields(args)?;
            let n = secs(args)?;
            let now = crate::worker::now()?;
            let changed=tx.execute("UPDATE ozma_actions SET expires=? WHERE action_id=? AND token=? AND route=? AND state IN ('claimed','running') AND expires>? AND generation=(SELECT generation FROM ozma_action_routes WHERE route=? AND enabled=1)",params![now+n*1_000_000_000,a,t,r,now,r]).map_err(|_|503u16)?;
            if changed != 1 {
                return Err(409);
            }
            Ok(json!({"action_id":a,"route":r,"token":t,"expires":now+n*1_000_000_000}))
        }
        "recover" => {
            let now = crate::worker::now()?;
            tx.execute("UPDATE ozma_actions SET state='ready',token=NULL WHERE state='claimed' AND expires<=?",[now]).map_err(|_|503u16)?;
            tx.execute("UPDATE ozma_actions SET state='uncertain',token=NULL WHERE state IN ('running','cancel_requested') AND expires<=?",[now]).map_err(|_|503u16)?;
            Ok(json!({}))
        }
        "state" => {
            let a = id(args)?;
            let row: Option<(String, Option<String>)> = tx
                .query_row(
                    "SELECT state,result FROM ozma_actions WHERE action_id=?",
                    [a],
                    |x| Ok((x.get(0)?, x.get(1)?)),
                )
                .optional()
                .map_err(|_| 503u16)?;
            let Some((s, r)) = row else { return Err(409) };
            let mut st=tx.prepare("SELECT kind FROM ozma_action_receipts WHERE action_id=? ORDER BY seq LIMIT 256").map_err(|_|503u16)?;
            let rs = st
                .query_map([a], |x| x.get::<_, String>(0))
                .map_err(|_| 503u16)?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| 503u16)?;
            Ok(
                json!({"state":s,"result":r.and_then(|x|serde_json::from_str::<Value>(&x).ok()),"receipts":rs}),
            )
        }
        "cancel" => {
            let a = id(args)?;
            let actor = args
                .get("actor")
                .and_then(Value::as_str)
                .filter(|x| !x.is_empty())
                .ok_or(400u16)?;
            if tx.execute("UPDATE ozma_actions SET state=CASE WHEN state='running' THEN 'cancel_requested' ELSE 'cancelled' END,actor=? WHERE action_id=? AND state IN ('ready','claimed','running')",params![actor,a]).map_err(|_|503u16)?!=1{return Err(409)}
            Ok(json!({"action_id":a}))
        }
        "reconcile" => {
            let a = id(args)?;
            let actor = args
                .get("actor")
                .and_then(Value::as_str)
                .filter(|x| !x.is_empty())
                .ok_or(400u16)?;
            let evidence = args
                .get("evidence")
                .and_then(Value::as_str)
                .filter(|x| !x.is_empty())
                .ok_or(400u16)?;
            let outcome = args
                .get("outcome")
                .and_then(Value::as_str)
                .filter(|x| ["finished", "cancelled", "ready"].contains(x))
                .ok_or(400u16)?;
            if tx.execute("UPDATE ozma_actions SET state=?,evidence=?,actor=?,token=NULL WHERE action_id=? AND state='uncertain'",params![outcome,evidence,actor,a]).map_err(|_|503u16)?!=1{return Err(409)}
            Ok(json!({"action_id":a,"state":outcome}))
        }
        _ => Err(400),
    })();
    match out {
        Ok(v) => {
            tx.commit().map_err(|_| 503u16)?;
            Ok(v)
        }
        Err(e) => Err(e),
    }
}
fn execute(db: &mut Connection, args: &Value) -> Result<Value, u16> {
    let (a, t, r) = lease_fields(args)?;
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now()?;
    let row:Option<(String,String,i64)>=tx.query_row("SELECT a.envelope,a.digest,a.generation FROM ozma_actions a JOIN ozma_action_routes r USING(route) WHERE a.action_id=? AND a.token=? AND a.route=? AND a.state='claimed' AND a.expires>? AND r.generation=a.generation AND r.enabled=1 AND r.operation='text.report' AND r.version='1' AND r.package='builtin:text.report:1' AND r.capability='report'",params![a,t,r,now],|x|Ok((x.get(0)?,x.get(1)?,x.get(2)?))).optional().map_err(|_|503u16)?;
    let Some((envelope, digest, generation)) = row else {
        return Err(409);
    };
    let actual = format!("{:x}", Sha256::digest(envelope.as_bytes()));
    if actual != digest {
        return Err(409);
    }
    let parsed: ozma_broker_contracts::StrictJson =
        serde_json::from_str(&envelope).map_err(|_| 409u16)?;
    let v = parsed.0;
    let payload = v.get("payload").ok_or(409u16)?;
    if v.get("version").and_then(Value::as_i64) != Some(1)
        || v.get("route").and_then(Value::as_str) != Some(r)
        || v.get("generation").and_then(Value::as_i64) != Some(generation)
        || v.get("action_id").and_then(Value::as_str) != Some(a)
        || v.get("due")
            .is_some_and(|x| x.as_i64().is_none_or(|t| t > now))
        || v.get("expires")
            .is_some_and(|x| x.as_i64().is_none_or(|t| t <= now))
    {
        return Err(409);
    }
    let text = payload.get("text").and_then(Value::as_str).ok_or(409u16)?;
    if payload.as_object().is_none_or(|o| o.len() != 1) || text.len() > 60000 {
        return Err(409);
    }
    if tx.execute("UPDATE ozma_actions SET state='running' WHERE action_id=? AND token=? AND state='claimed'",params![a,t]).map_err(|_|503u16)?!=1{return Err(409)}
    tx.commit().map_err(|_| 503u16)?;
    let result = json!({"bytes":text.len(),"chars":text.chars().count(),"words":text.split_whitespace().count(),"lines":text.lines().count()});
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let now = crate::worker::now()?;
    if tx.execute("UPDATE ozma_actions SET state='finished',result=?,token=NULL WHERE action_id=? AND token=? AND state IN ('running','cancel_requested') AND expires>?",params![result.to_string(),a,t,now]).map_err(|_|503u16)?!=1{return Err(409)}
    tx.commit().map_err(|_| 503u16)?;
    Ok(json!({"action_id":a,"result":result}))
}
