use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

fn route_ok(s: &str) -> bool {
    (1..=200).contains(&s.len())
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}
fn ascii_json(s: String) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if (c as u32) < 0x7f {
            out.push(c);
        } else {
            let mut emit = |n: u16| out.push_str(&format!("\\u{n:04x}"));
            let n = c as u32;
            if n <= 0xffff {
                emit(n as u16);
            } else {
                let n = n - 0x10000;
                emit((0xd800 + (n >> 10)) as u16);
                emit((0xdc00 + (n & 0x3ff)) as u16);
            }
        }
    }
    out
}
pub(crate) fn canonical(v: &Value) -> Result<String, u16> {
    match v {
        Value::Object(m) => {
            let mut keys: Vec<_> = m.keys().collect();
            keys.sort();
            Ok(format!(
                "{{{}}}",
                keys.into_iter()
                    .map(|k| Ok(format!(
                        "{}:{}",
                        serde_json::to_string(k).map_err(|_| 400u16)?,
                        canonical(&m[k])?
                    )))
                    .collect::<Result<Vec<_>, u16>>()?
                    .join(",")
            ))
        }
        Value::Array(a) => Ok(format!(
            "[{}]",
            a.iter()
                .map(canonical)
                .collect::<Result<Vec<_>, _>>()?
                .join(",")
        )),
        _ => serde_json::to_string(v).map(ascii_json).map_err(|_| 400u16),
    }
}
pub(crate) fn route_check(db: &Connection, route: &str, generation: i64) -> Result<(), u16> {
    let r: bool = db.query_row("SELECT EXISTS(SELECT 1 FROM ozma_action_routes WHERE generation=?1 AND enabled=1 AND operation='text.report' AND version='1' AND package='builtin:text.report:1' AND capability='report' AND route=?2)",rusqlite::params![generation,route],|r|r.get(0)).map_err(|_|503u16)?;
    if r {
        Ok(())
    } else {
        Err(409)
    }
}
pub fn dispatch(db: &mut Connection, op: &str, args: &Value) -> Result<Value, u16> {
    if op != "submit" && op != "admit" {
        return Err(400u16);
    }
    let route = args.get("route").and_then(Value::as_str).ok_or(400u16)?;
    let generation = args
        .get("generation")
        .and_then(Value::as_i64)
        .filter(|n| *n > 0)
        .ok_or(400u16)?;
    if !route_ok(route) {
        return Err(400u16);
    }
    route_check(db, route, generation)?;
    let channel = format!("actions:{route}");
    if op == "submit" {
        let id = args
            .get("action_id")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty() && s.len() <= 255)
            .ok_or(400u16)?;
        let payload = args
            .get("payload")
            .filter(|p| p.as_object().is_some_and(|m| m.len() == 1))
            .ok_or(400u16)?;
        let text = payload.get("text").and_then(Value::as_str).ok_or(400u16)?;
        if text.len() > 60000 {
            return Err(400);
        }
        let mut o = serde_json::Map::new();
        o.insert("version".into(), json!(1));
        o.insert("action_id".into(), json!(id));
        o.insert("route".into(), json!(route));
        o.insert("generation".into(), json!(generation));
        o.insert("payload".into(), payload.clone());
        for k in ["due", "expires"] {
            if let Some(v) = args.get(k) {
                if !v.is_i64() {
                    return Err(400);
                }
                o.insert(k.into(), v.clone());
            }
        }
        let due = args.get("due").and_then(Value::as_i64);
        let expires = args.get("expires").and_then(Value::as_i64);
        let bytes = canonical(&Value::Object(o))?.into_bytes();
        let tx = db
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|_| 503u16)?;
        route_check(&tx, route, generation)?;
        let now = crate::worker::now()?;
        let exists: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM ozmaqueue WHERE channel=?1 AND id=?2)",
                rusqlite::params![channel, id],
                |r| r.get(0),
            )
            .map_err(|_| 503u16)?;
        crate::enqueue(&tx, &channel, id, &bytes, now)?;
        if !exists {
            let changed = tx
                .execute(
                    "UPDATE ozmaqueue SET ready=?1,expires_ns=?2 WHERE channel=?3 AND id=?4",
                    rusqlite::params![due.unwrap_or(now), expires, channel, id],
                )
                .map_err(|_| 503u16)?;
            if changed != 1 {
                return Err(503u16);
            }
        }
        tx.commit().map_err(|_| 503u16)?;
        return Ok(json!({"action_id":id}));
    }
    let item = crate::worker::claim(db, &channel, 30, 5)?;
    if item.is_null() {
        return Ok(Value::Null);
    }
    let result = (|| -> Result<Value, u16> {
        let message_id = item["id"].as_str().ok_or(400u16)?;
        let token = item["token"].as_str().ok_or(400u16)?.to_owned();
        let bytes = item["body"]
            .as_array()
            .ok_or(400u16)?
            .iter()
            .map(|x| x.as_u64().and_then(|n| u8::try_from(n).ok()).ok_or(400u16))
            .collect::<Result<Vec<_>, _>>()?;
        let strict: ozma_broker_contracts::StrictJson =
            serde_json::from_slice(&bytes).map_err(|_| 400u16)?;
        let v = strict.0;
        if v.as_object().is_none_or(|m| {
            m.keys().any(|k| {
                ![
                    "version",
                    "action_id",
                    "route",
                    "generation",
                    "payload",
                    "due",
                    "expires",
                ]
                .contains(&k.as_str())
            }) || !["version", "action_id", "route", "generation", "payload"]
                .iter()
                .all(|k| m.contains_key(*k))
        }) {
            return Err(400);
        }
        // Python producers may assign a separate transport identity.
        let id = v["action_id"]
            .as_str()
            .filter(|id| !id.is_empty() && id.len() <= 255 && !id.contains('\0'))
            .ok_or(400u16)?;
        if v["version"].as_i64() != Some(1)
            || v["route"].as_str() != Some(route)
            || v["generation"].as_i64() != Some(generation)
            || v["payload"].as_object().is_none_or(|m| m.len() != 1)
            || v["payload"]["text"]
                .as_str()
                .is_none_or(|s| s.len() > 60000)
        {
            return Err(400);
        }
        for k in ["due", "expires"] {
            if v.get(k).is_some_and(|x| x.as_i64().is_none()) {
                return Err(400u16);
            }
        }
        let raw = canonical(&v)?;
        let digest = format!("{:x}", Sha256::digest(raw.as_bytes()));
        let tx = db
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|_| 503u16)?;
        route_check(&tx, route, generation)?;
        let now = crate::worker::now()?;
        let owned:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM ozmaqueue WHERE channel=?1 AND id=?2 AND token=?3 AND status='leased' AND ready>?4 AND (expires_ns IS NULL OR expires_ns>?4))",rusqlite::params![channel,message_id,token,now],|r|r.get(0)).map_err(|_|503u16)?;
        if !owned {
            return Err(409);
        }
        let old: Option<String> = tx
            .query_row(
                "SELECT digest FROM ozma_actions WHERE action_id=?1",
                [&id],
                |r| r.get(0),
            )
            .optional()
            .map_err(|_| 503u16)?;
        if old.as_ref().is_some_and(|d| d != &digest) {
            return Err(409);
        }
        tx.execute("INSERT OR IGNORE INTO ozma_actions(action_id,digest,route,generation,envelope,state,created) VALUES(?1,?2,?3,?4,?5,'ready',?6)",rusqlite::params![id,digest,route,generation,raw,now]).map_err(|_|503u16)?;
        let persisted: Option<String> = tx
            .query_row(
                "SELECT digest FROM ozma_actions WHERE action_id=?1",
                [&id],
                |r| r.get(0),
            )
            .optional()
            .map_err(|_| 503u16)?;
        if persisted.as_deref() != Some(digest.as_str()) {
            return Err(503u16);
        }
        let changed=tx.execute("UPDATE ozmaqueue SET status='done',token=NULL,body=NULL,checkpoint=NULL,ready=?1 WHERE channel=?2 AND id=?3 AND token=?4",rusqlite::params![now,channel,message_id,token]).map_err(|_|503u16)?;
        if changed != 1 {
            return Err(409u16);
        }
        tx.commit().map_err(|_| 503u16)?;
        Ok(json!({"action_id":id}))
    })();
    if result.is_err() {
        if let (Some(id), Some(tok)) = (item["id"].as_str(), item["token"].as_str()) {
            let _ = crate::worker::settle(db, &channel, id, tok, false, 0, 5);
        }
    }
    result
}
