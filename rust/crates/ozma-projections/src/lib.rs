//! Live projection handlers validate scoped edits and controls, then atomically record their ledger and outbox events.

use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

fn canon(v: &Value) -> String {
    serde_json::to_string(v).unwrap_or_default()
}
fn hash(s: &[u8]) -> String {
    format!("{:x}", Sha256::digest(s))
}
fn err(code: u16) -> Result<Value, u16> {
    Err(code)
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
        "control" => 5,
        _ => return err(400),
    };
    if args.as_object().map_or(usize::MAX, |a| a.len()) != expected_args {
        return err(400);
    }
    if user == "guest"
        || tx
            .query_row(
                "SELECT 1 FROM grants WHERE name=? AND app='draw' AND capability='draw'",
                [user],
                |r| r.get::<_, i32>(0),
            )
            .optional()
            .map_err(|_| 503u16)?
            .is_none()
    {
        return err(403);
    }
    if tx
        .query_row(
            "SELECT 1 FROM apps WHERE id='draw' AND kind='draw' AND pin=?",
            [pin],
            |r| r.get::<_, i32>(0),
        )
        .optional()
        .map_err(|_| 503u16)?
        .is_none()
    {
        return err(403);
    }
    let (generation, edit, control) = tx
        .query_row(
            "SELECT generation,edit,control FROM live_policy WHERE name=?",
            [user],
            |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, bool>(1)?,
                    r.get::<_, bool>(2)?,
                ))
            },
        )
        .optional()
        .map_err(|_| 503u16)?
        .unwrap_or((0, false, false));
    if op == "live" {
        let note_grant = tx
            .query_row(
                "SELECT 1 FROM grants WHERE name=? AND app='notes' AND capability='notes'",
                [user],
                |r| r.get::<_, i32>(0),
            )
            .optional()
            .map_err(|_| 503u16)?
            .is_some();
        let note = if note_grant {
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
        if note_grant {
            let mut st=tx.prepare("SELECT q.id,q.status,q.paused,l.ref FROM ozmaqueue q JOIN delta_ledger l ON l.point=q.id WHERE q.status='ready' AND q.channel='delivery.state' AND l.scope=? AND l.kind='org.ozma.delivery.state/1' ORDER BY q.seq DESC LIMIT 50").map_err(|_|503u16)?;
            let scope = canon(&json!([user, "notes"]));
            let rows=st.query_map([scope],|r|{let rf:String=r.get(3)?; let version=serde_json::from_str::<Value>(&rf).ok().and_then(|v|v.get("version").and_then(Value::as_i64)).unwrap_or(0); Ok(json!({"id":r.get::<_,String>(0)?,"status":r.get::<_,String>(1)?,"paused":r.get::<_,bool>(2)?,"version":version}))}).map_err(|_|503u16)?;
            for x in rows {
                items.push(x.map_err(|_| 503u16)?);
            }
        }
        tx.commit().map_err(|_| 503u16)?;
        return Ok(
            json!({"generation":generation,"edit":edit && note_grant,"control":control && note_grant,"notes":note,"items":items}),
        );
    }
    if op != "edit" && op != "control" {
        return err(400);
    }
    let gen = args
        .get("generation")
        .and_then(Value::as_i64)
        .ok_or(400u16)?;
    if gen != generation {
        return err(409);
    }
    let rid = args
        .get("request_id")
        .and_then(Value::as_str)
        .ok_or(400u16)?;
    let notes = tx
        .query_row(
            "SELECT 1 FROM grants WHERE name=? AND app='notes' AND capability='notes'",
            [user],
            |r| r.get::<_, i32>(0),
        )
        .optional()
        .map_err(|_| 503u16)?
        .is_some();
    if !notes {
        return err(403);
    }
    if (op == "edit" && !edit) || (op == "control" && !control) {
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
    let (scope, kind, reference, parents, channel) = if op == "edit" {
        if !edit {
            return err(403);
        };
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
        let base = old;
        let version = old + 1;
        let reference = json!({"pin":tx.query_row("SELECT pin FROM apps WHERE id='notes' AND kind='notes'",[],|r|r.get::<_,String>(0)).optional().map_err(|_|503u16)?.ok_or(503u16)?,"base":base,"version":version,"sha256":hash(value.as_bytes())});
        let parent = tx
            .query_row(
                "SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1",
                [&scope],
                |r| r.get::<_, String>(0),
            )
            .optional()
            .map_err(|_| 503u16)?;
        (
            scope,
            "org.ozma.delivery.state/1".to_string(),
            reference,
            parent.into_iter().collect::<Vec<_>>(),
            "delivery.state".to_string(),
        )
    } else {
        if !control {
            return err(403);
        }
        let id = args.get("id").and_then(Value::as_str).ok_or(400u16)?;
        let paused = args.get("paused").and_then(Value::as_bool).ok_or(400u16)?;
        let expected = args
            .get("expected")
            .and_then(Value::as_bool)
            .ok_or(400u16)?;
        if paused == expected {
            return err(400);
        }
        let item=tx.query_row("SELECT q.paused FROM ozmaqueue q JOIN delta_ledger l ON q.id=l.point WHERE q.id=? AND q.channel='delivery.state' AND q.status='ready' AND l.scope=? AND l.kind='org.ozma.delivery.state/1'",rusqlite::params![id,canon(&json!([user,"notes"]))],|r|r.get::<_,bool>(0)).optional().map_err(|_|503u16)?.ok_or(409u16)?;
        if item != expected {
            return err(409);
        }
        let scope = canon(&json!([user, "draw.control", id]));
        let kind = "org.ozma.draw.control/1".to_string();
        let reference = json!({"paused":paused,"expected":expected});
        let parent = tx
            .query_row(
                "SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1",
                [&scope],
                |r| r.get::<_, String>(0),
            )
            .optional()
            .map_err(|_| 503u16)?;
        (
            scope,
            kind,
            reference,
            parent.into_iter().collect::<Vec<_>>(),
            "draw.control".to_string(),
        )
    };
    let identity = json!([scope, kind, reference, parents]);
    let pt = hash(canon(&identity).as_bytes());
    if op == "edit" {
        let value = args.get("value").and_then(Value::as_str).ok_or(400u16)?;
        let version = reference["version"].as_i64().ok_or(503u16)?;
        tx.execute("INSERT INTO state(name,app,value,version) VALUES(?,'notes',?,?) ON CONFLICT(name,app) DO UPDATE SET value=excluded.value,version=excluded.version",rusqlite::params![user,value,version]).map_err(|_|503u16)?;
    } else {
        let id = args["id"].as_str().ok_or(400u16)?;
        let paused = args["paused"].as_bool().ok_or(400u16)?;
        let expected = args["expected"].as_bool().ok_or(400u16)?;
        let n=tx.execute("UPDATE ozmaqueue SET paused=? WHERE id=? AND channel='delivery.state' AND status='ready' AND paused=?",rusqlite::params![paused,id,expected]).map_err(|_|503u16)?;
        if n != 1 {
            return err(409);
        }
    }
    tx.execute(
        "INSERT INTO delta_ledger(scope,point,kind,ref,parents) VALUES(?,?,?,?,?)",
        rusqlite::params![scope, pt, kind, canon(&reference), canon(&json!(parents))],
    )
    .map_err(|_| 503u16)?;
    let bytes = canon(&if op == "control" {
        json!({"scope":scope,"point":pt,"id":args["id"],"paused":args["paused"]})
    } else {
        json!({"scope":scope,"point":pt,"version":reference["version"]})
    })
    .into_bytes();
    if tx
        .query_row(
            "SELECT 1 FROM ozmaqueue_policy WHERE channel=?",
            [&channel],
            |r| r.get::<_, i32>(0),
        )
        .optional()
        .map_err(|_| 503u16)?
        .is_some()
    {
        return err(503);
    }
    tx.execute("INSERT INTO ozmaqueue(channel,id,digest,body,status,ready,attempts) VALUES(?,?,?,?,'ready',strftime('%s','now')*1000000000,0)",rusqlite::params![channel,pt,Sha256::digest(&bytes).to_vec(),bytes]).map_err(|_|503u16)?;
    tx.execute(
        "INSERT INTO live_receipts(name,request_id,digest,point) VALUES(?,?,?,?)",
        rusqlite::params![user, rid, digest, pt],
    )
    .map_err(|_| 503u16)?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(json!({"point":pt,"replayed":false}))
}
