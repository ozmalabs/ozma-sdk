//! Trusted local maintenance operations. Keep wire fields and transitions in
//! sync with ozma_sdk.maintenance; no lease secrets enter listings or errors.
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use rusqlite::{Connection, OpenFlags, OptionalExtension, Row, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use subtle::ConstantTimeEq;

const KEY: &str = "name=?1 AND workspace=?2 AND binding=?3 AND pin=?4";
const FIELDS: &str = "id,pin,state,attempt,deadline,available,finished";

fn job(r: &Row<'_>) -> rusqlite::Result<Value> {
    Ok(json!({"id":r.get::<_,u64>(0)?,"pin":r.get::<_,String>(1)?,
        "state":r.get::<_,String>(2)?,"attempt":r.get::<_,u64>(3)?,
        "deadline":r.get::<_,Option<u64>>(4)?,"available":r.get::<_,u64>(5)?,
        "finished":r.get::<_,Option<u64>>(6)?}))
}

fn storage(_: rusqlite::Error) -> String {
    "maintenance database unavailable".into()
}

pub fn execute(
    root: &Path,
    scope: [&str; 3],
    command: &str,
    target: Option<(&str, u64, &str)>,
    token: Option<&str>,
) -> Result<Value, String> {
    let mut db =
        Connection::open_with_flags(root.join("host.sqlite"), OpenFlags::SQLITE_OPEN_READ_WRITE)
            .map_err(storage)?;
    db.busy_timeout(Duration::from_secs(2)).map_err(storage)?;
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(storage)?;
    let view = if command == "jobs" {
        "maintenance_scope JOIN maintenance_limits USING(workspace,pin,binding)"
    } else {
        "maintenance_allowed"
    };
    let (pin,lease,max_attempts,retry):(String,u64,u64,u64)=tx.query_row(
        &format!("SELECT pin,lease_ms,max_attempts,retry_ms FROM {view} WHERE name=? AND workspace=? AND binding=?"),scope,
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional().map_err(storage)?.ok_or("missing maintenance authority")?;
    let [name, app, binding] = scope;
    let key = [name, app, binding, &pin];
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "invalid clock")?
        .as_millis() as u64;
    tx.execute(&format!("UPDATE maintenance_jobs SET state='unknown',token=NULL,deadline=NULL WHERE {KEY} AND state='running' AND deadline<=?5"),(name,app,binding,&pin,now)).map_err(storage)?;
    let result = match command {
        "jobs" => {
            let mut stmt = tx
                .prepare(&format!(
                    "SELECT {FIELDS} FROM maintenance_jobs WHERE {KEY} ORDER BY id"
                ))
                .map_err(storage)?;
            let rows = stmt
                .query_map(key, job)
                .map_err(storage)?
                .collect::<rusqlite::Result<Vec<_>>>()
                .map_err(storage)?;
            Value::Array(rows)
        }
        "claim" => {
            let next=tx.query_row(&format!("SELECT id,attempt FROM maintenance_jobs WHERE {KEY} AND state='pending' AND available<=?5 ORDER BY available,id LIMIT 1"),
                (name,app,binding,&pin,now),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?))).optional().map_err(storage)?;
            if let Some((id, attempt)) = next {
                let mut bytes = [0u8; 32];
                getrandom::getrandom(&mut bytes).map_err(|_| "random source unavailable")?;
                let secret = URL_SAFE_NO_PAD.encode(bytes);
                let digest = format!("{:x}", Sha256::digest(secret.as_bytes()));
                let deadline = now + lease;
                tx.execute(&format!("UPDATE maintenance_jobs SET state='running',attempt=attempt+1,token=?6,deadline=?7 WHERE {KEY} AND id=?5"),(name,app,binding,&pin,id,digest,deadline)).map_err(storage)?;
                json!({"pin":pin,"id":id,"token":secret,"attempt":attempt+1,"deadline":deadline})
            } else {
                Value::Null
            }
        }
        "finish" | "resolve" => {
            let (expected, id, outcome) = target.ok_or("missing target")?;
            if expected != pin || !matches!(outcome, "completed" | "failed" | "retry") {
                return Err("invalid target or outcome".into());
            }
            let target = (name, app, binding, &pin, id);
            let (row, stored) = tx
                .query_row(
                    &format!("SELECT {FIELDS},token FROM maintenance_jobs WHERE {KEY} AND id=?5"),
                    target,
                    |r| Ok((job(r)?, r.get::<_, Option<String>>(7)?)),
                )
                .optional()
                .map_err(storage)?
                .ok_or("stale job")?;
            let digest = if command == "finish" {
                let secret = token
                    .filter(|s| !s.is_empty())
                    .ok_or("missing lease token")?;
                let digest = format!("{:x}", Sha256::digest(secret.as_bytes()));
                let valid =
                    stored.is_some_and(|s| bool::from(s.as_bytes().ct_eq(digest.as_bytes())));
                if valid && row["state"] == "completed" && outcome == "completed" {
                    tx.commit().map_err(storage)?;
                    return Ok(row);
                }
                if !valid || row["state"] != "running" {
                    tx.commit().map_err(storage)?;
                    return Err("stale or expired lease".into());
                }
                (outcome == "completed").then_some(digest)
            } else {
                if row["state"] != "unknown" {
                    return Err("resolve only unknown jobs".into());
                }
                None
            };
            let pending = outcome == "retry"
                && row["attempt"].as_u64().ok_or("invalid attempt")? < max_attempts;
            let state = if pending {
                "pending"
            } else if outcome == "completed" {
                "completed"
            } else {
                "failed"
            };
            tx.query_row(&format!("UPDATE maintenance_jobs SET state=?6,available=coalesce(?7,available),finished=?8,token=?9,deadline=NULL WHERE {KEY} AND id=?5 RETURNING {FIELDS}"),
                (name,app,binding,&pin,id,state,pending.then_some(now+retry),(!pending).then_some(now),digest),job).map_err(storage)?
        }
        _ => return Err("unknown command".into()),
    };
    tx.commit().map_err(storage)?;
    Ok(result)
}
