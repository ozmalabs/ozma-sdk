//! Live projection handlers validate scoped edits and controls, then atomically record their ledger and outbox events.

use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};

fn canon(v: &Value) -> String {
    serde_json::to_string(v).unwrap_or_default()
}
fn hash(s: &[u8]) -> String {
    format!("{:x}", Sha256::digest(s))
}
fn err(code: u16) -> Result<Value, u16> {
    Err(code)
}
fn now_ns() -> Result<i64, u16> {
    let ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| 503u16)?
        .as_nanos();
    i64::try_from(ns).map_err(|_| 503)
}

pub fn handle(conn: &mut Connection, request: Value) -> Result<Value, u16> {
    let tx = conn
        .transaction_with_behavior(
            if request.get("operation").and_then(Value::as_str) == Some("live") {
                rusqlite::TransactionBehavior::Deferred
            } else {
                rusqlite::TransactionBehavior::Immediate
            },
        )
        .map_err(|_| 503u16)?;
    let user = request.get("user").and_then(Value::as_str).ok_or(400u16)?;
    let pin = request.get("pin").and_then(Value::as_str).ok_or(400u16)?;
    let op = request
        .get("operation")
        .and_then(Value::as_str)
        .ok_or(400u16)?;
    let args = request.get("args").ok_or(400u16)?;
    let expected_args = match op {
        "live" => 0,
        "edit" => 4,
        "control" => 6,
        _ => return err(400),
    };
    if args.as_object().map_or(usize::MAX, |a| a.len()) != expected_args {
        return err(400);
    }
    let auth = ozma_authority::projection(&tx, user, pin)?;
    let generation = auth.generation;
    if op == "live" {
        let now = now_ns()?;
        let note = if auth.notes_pin.is_some() {
            tx.query_row(
                "SELECT value,version FROM state WHERE name=? AND app='notes'",
                [user],
                |r| Ok(json!({"value":r.get::<_,String>(0)?,"version":r.get::<_,i64>(1)?})),
            )
            .optional()
            .map_err(|_| 503u16)?
            .or(Some(json!({"value":"","version":0})))
        } else {
            None
        };
        let mut items = Vec::new();
        if auth.notes_pin.is_some() {
            let mut st = tx.prepare("SELECT q.id,q.status,q.paused,q.control_epoch,l.ref FROM ozmaqueue q JOIN delta_ledger l ON l.point=q.id WHERE q.status='ready' AND q.channel='delivery.state' AND l.scope=? AND l.kind='org.ozma.delivery.state/1' AND (q.expires_ns IS NULL OR q.expires_ns>?) ORDER BY q.seq DESC LIMIT 50").map_err(|_|503u16)?;
            let scope = canon(&json!([user, "notes"]));
            let rows=st.query_map(rusqlite::params![scope,now],|r| { let rf:String=r.get(4)?; let version=serde_json::from_str::<Value>(&rf).ok().and_then(|v|v.get("version").and_then(Value::as_i64)).unwrap_or(0); Ok(json!({"id":r.get::<_,String>(0)?,"status":r.get::<_,String>(1)?,"paused":r.get::<_,bool>(2)?,"epoch":r.get::<_,i64>(3)?,"version":version})) }).map_err(|_|503u16)?;
            for item in rows {
                items.push(item.map_err(|_| 503u16)?);
            }
        }
        tx.commit().map_err(|_| 503u16)?;
        return Ok(
            json!({"generation":generation,"edit":auth.edit && auth.notes_pin.is_some(),"control":auth.control && auth.notes_pin.is_some(),"notes":note,"items":items}),
        );
    }
    let gen = args
        .get("generation")
        .and_then(Value::as_i64)
        .ok_or(400u16)?;
    auth.require(op, gen)?;
    let rid = args
        .get("request_id")
        .and_then(Value::as_str)
        .ok_or(400u16)?;
    if auth.notes_pin.is_none() {
        return err(403);
    }
    if rid.is_empty()
        || rid.len() > 128
        || !rid
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return err(400);
    }
    let digest = hash(canon(&request).as_bytes());
    if let Some((d, p)) = tx
        .query_row(
            "SELECT digest,point FROM live_receipts WHERE name=? AND request_id=?",
            rusqlite::params![user, rid],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)),
        )
        .optional()
        .map_err(|_| 503u16)?
    {
        if d == digest {
            tx.commit().map_err(|_| 503u16)?;
            return Ok(json!({"point":p,"replayed":true}));
        }
        return err(409);
    }
    let (scope, kind, reference, channel) = if op == "edit" {
        let expected = args.get("expected").and_then(Value::as_i64).ok_or(400u16)?;
        let value = args.get("value").and_then(Value::as_str).ok_or(400u16)?;
        if value.len() > 60000 {
            return err(400);
        }
        let old = tx
            .query_row(
                "SELECT version FROM state WHERE name=? AND app='notes'",
                [user],
                |r| r.get::<_, i64>(0),
            )
            .optional()
            .map_err(|_| 503u16)?
            .unwrap_or(0);
        if old != expected {
            return err(409);
        }
        let scope = canon(&json!([user, "notes"]));
        let version = old + 1;
        let reference = json!({"pin":auth.notes_pin,"base":old,"version":version,"sha256":hash(value.as_bytes())});
        (
            scope,
            "org.ozma.delivery.state/1".to_string(),
            reference,
            "delivery.state".to_string(),
        )
    } else {
        let id = args.get("id").and_then(Value::as_str).ok_or(400u16)?;
        let paused = args.get("paused").and_then(Value::as_bool).ok_or(400u16)?;
        let expected = args
            .get("expected")
            .and_then(Value::as_bool)
            .ok_or(400u16)?;
        let epoch = args.get("epoch").and_then(Value::as_i64).ok_or(400u16)?;
        if paused == expected {
            return err(400);
        }
        let now = now_ns()?;
        let item=tx.query_row("SELECT q.paused FROM ozmaqueue q JOIN delta_ledger l ON q.id=l.point WHERE q.id=? AND q.channel='delivery.state' AND q.status='ready' AND l.scope=? AND l.kind='org.ozma.delivery.state/1' AND q.control_epoch=? AND (q.expires_ns IS NULL OR q.expires_ns>?)",rusqlite::params![id,canon(&json!([user,"notes"])),epoch,now],|r|r.get::<_,bool>(0)).optional().map_err(|_|503u16)?.ok_or(409u16)?;
        if item != expected {
            return err(409);
        }
        (
            canon(&json!([user, "draw.control", id])),
            "org.ozma.draw.control/1".to_string(),
            json!({"paused":paused,"expected":expected,"epoch":epoch}),
            "draw.control".to_string(),
        )
    };
    let pt = ozma_delta::append(&tx, &scope, &kind, &reference)?;
    if op == "edit" {
        let value = args["value"].as_str().ok_or(400u16)?;
        tx.execute("INSERT INTO state(name,app,value,version) VALUES(?,'notes',?,?) ON CONFLICT(name,app) DO UPDATE SET value=excluded.value,version=excluded.version",rusqlite::params![user,value,reference["version"].as_i64().ok_or(503u16)?]).map_err(|_|503u16)?;
    } else {
        let n=tx.execute("UPDATE ozmaqueue SET paused=? WHERE id=? AND channel='delivery.state' AND status='ready' AND paused=? AND control_epoch=? AND (expires_ns IS NULL OR expires_ns>?)",rusqlite::params![args["paused"].as_bool().ok_or(400u16)?,args["id"].as_str().ok_or(400u16)?,args["expected"].as_bool().ok_or(400u16)?,args["epoch"].as_i64().ok_or(400u16)?,now_ns()?]).map_err(|_|503u16)?;
        if n != 1 {
            return err(409);
        }
    }
    let bytes = canon(&if op == "control" {
        json!({"scope":scope,"point":pt,"id":args["id"],"paused":args["paused"]})
    } else {
        json!({"scope":scope,"point":pt,"version":reference["version"]})
    })
    .into_bytes();
    ozma_queue::enqueue(&tx, &channel, &pt, &bytes, now_ns()?)?;
    tx.execute(
        "INSERT INTO live_receipts(name,request_id,digest,point) VALUES(?,?,?,?)",
        rusqlite::params![user, rid, digest, pt],
    )
    .map_err(|_| 503u16)?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(json!({"point":pt,"replayed":false}))
}
