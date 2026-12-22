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
    run(tx, scope, command, target, token, None, None)
}

pub fn delegated(
    db: &mut Connection,
    digest: &str,
    path: &str,
    body: &[u8],
) -> Result<crate::api::Reply, u16> {
    let input: Value = serde_json::from_slice(body).map_err(|_| 400u16)?;
    let mut sequence = None;
    let (command, target, token) = if path == "/maintenance/claim" {
        if input == json!({}) {
            ("claim", None, None)
        } else {
            if input.as_object().map(|v| v.len()) != Some(2) {
                return Err(400);
            }
            sequence = Some(
                input["sequence"]
                    .as_u64()
                    .filter(|n| *n > 0 && *n < 1 << 53)
                    .ok_or(400u16)?,
            );
            let secret = input["token"]
                .as_str()
                .filter(|s| {
                    s.len() == 43
                        && s.bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
                })
                .ok_or(400u16)?;
            ("claim", None, Some(secret))
        }
    } else if path == "/maintenance/finish" && input.as_object().is_some_and(|v| v.len() == 4) {
        let id = input["id"]
            .as_u64()
            .filter(|i| *i > 0 && *i <= i64::MAX as u64)
            .ok_or(400u16)?;
        let outcome = input["outcome"]
            .as_str()
            .filter(|v| matches!(*v, "completed" | "retry" | "failed"))
            .ok_or(400u16)?;
        let secret = input["token"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or(400u16)?;
        (
            "finish",
            Some((input["pin"].as_str().ok_or(400u16)?, id, outcome)),
            Some(secret),
        )
    } else {
        return Err(400);
    };
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let (user,app,binding,handle,worker):(String,String,String,String,String)=tx.query_row(
        "SELECT name,workspace,binding,handle,worker FROM worker_credentials JOIN maintenance_allowed USING(name,workspace,pin,binding) WHERE digest=? AND expires>unixepoch()",
        [digest],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).map_err(|_|403u16)?;
    if sequence.is_some()
        && !tx
            .table_exists(None, "worker_recovery")
            .map_err(|_| 503u16)?
    {
        return Err(403);
    }
    let mut result = run(
        tx,
        [&user, &app, &binding],
        command,
        target,
        token,
        Some((&handle, &worker)),
        sequence,
    )
    .map_err(|e| match e.as_str() {
        "maintenance database unavailable" | "random source unavailable" | "invalid clock" => {
            503u16
        }
        "missing maintenance authority" => 403,
        _ => 409,
    })?;
    if result.is_null() {
        return Ok((204, "application/octet-stream", vec![], vec![]));
    }
    result["worker"] = json!(worker);
    Ok(crate::api::json_reply(200, result))
}

fn run(
    tx: rusqlite::Transaction<'_>,
    scope: [&str; 3],
    command: &str,
    target: Option<(&str, u64, &str)>,
    token: Option<&str>,
    remote: Option<(&str, &str)>,
    sequence: Option<u64>,
) -> Result<Value, String> {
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
    // One recovery record per credential. Reconstruct a live lease from the
    // supplied secret only after matching its digest and original assignment.
    let mut recovery = None;
    if let (Some((handle, _)), Some(secret)) = (remote, token) {
        if tx.table_exists(None, "worker_recovery").map_err(storage)? {
            let digest = format!("{:x}", Sha256::digest(secret.as_bytes()));
            let previous=tx.query_row("SELECT sequence,digest,job,outcome,receipt FROM worker_recovery WHERE handle=?",[handle],|r|Ok((r.get::<_,u64>(0)?,r.get::<_,String>(1)?,r.get::<_,Option<u64>>(2)?,r.get::<_,Option<String>>(3)?,r.get::<_,Option<String>>(4)?))).optional().map_err(storage)?;
            if let Some(seq) = sequence {
                let last = previous.as_ref().map_or(0, |p| p.0);
                if seq != last && seq != last + 1 {
                    return Err("invalid sequence".into());
                }
                if let Some((_, stored, id, _, _)) = previous {
                    let same = bool::from(stored.as_bytes().ct_eq(digest.as_bytes()));
                    if same != (seq == last) {
                        return Err("conflicting claim".into());
                    }
                    if let Some(id) = id {
                        let live=tx.query_row(&format!("SELECT attempt,deadline FROM maintenance_jobs JOIN worker_leases USING(name,workspace,binding,pin,id) WHERE {KEY} AND id=?5 AND handle=?6 AND token=?7 AND state='running'"),(name,app,binding,&pin,id,handle,stored),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?))).optional().map_err(storage)?;
                        if let Some((attempt, deadline)) = live {
                            if !same {
                                return Err("outstanding lease".into());
                            }
                            tx.commit().map_err(storage)?;
                            return Ok(
                                json!({"pin":pin,"id":id,"token":secret,"attempt":attempt,"deadline":deadline}),
                            );
                        }
                        if same {
                            return Err("lease no longer active".into());
                        }
                    } else if same {
                        tx.commit().map_err(storage)?;
                        return Ok(Value::Null);
                    }
                }
                recovery = Some((handle, digest));
            } else if let (
                Some((_, stored, Some(job), saved, receipt)),
                Some((expected, id, outcome)),
            ) = (previous, target)
            {
                if job == id
                    && expected == pin
                    && bool::from(stored.as_bytes().ct_eq(digest.as_bytes()))
                {
                    if let Some(raw) = receipt {
                        if saved.as_deref() != Some(outcome) {
                            return Err("conflicting outcome".into());
                        }
                        tx.commit().map_err(storage)?;
                        return serde_json::from_str(&raw)
                            .map_err(|_| "maintenance database unavailable".into());
                    }
                    recovery = Some((handle, digest));
                }
            }
        }
    }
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
                if let Some((handle, worker)) = remote {
                    tx.execute("INSERT OR REPLACE INTO worker_leases(name,workspace,binding,pin,id,handle,worker) VALUES(?,?,?,?,?,?,?)",(name,app,binding,&pin,id,handle,worker)).map_err(storage)?;
                } else if tx.table_exists(None, "worker_leases").map_err(storage)? {
                    tx.execute(
                        &format!("DELETE FROM worker_leases WHERE {KEY} AND id=?5"),
                        (name, app, binding, &pin, id),
                    )
                    .map_err(storage)?;
                }
                let secret = if let Some(s) = token {
                    s.to_owned()
                } else {
                    let mut bytes = [0u8; 32];
                    getrandom::getrandom(&mut bytes).map_err(|_| "random source unavailable")?;
                    URL_SAFE_NO_PAD.encode(bytes)
                };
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
            if command == "finish"
                && remote.is_none()
                && tx.table_exists(None, "worker_leases").map_err(storage)?
                && tx
                    .query_row(
                        &format!("SELECT 1 FROM worker_leases WHERE {KEY} AND id=?5"),
                        target,
                        |_| Ok(()),
                    )
                    .optional()
                    .map_err(storage)?
                    .is_some()
            {
                return Err("worker credential required".into());
            }
            if let Some((handle, _)) = remote {
                if tx
                    .query_row(
                        &format!("SELECT 1 FROM worker_leases WHERE {KEY} AND id=?5 AND handle=?6"),
                        (name, app, binding, &pin, id, handle),
                        |_| Ok(()),
                    )
                    .optional()
                    .map_err(storage)?
                    .is_none()
                {
                    return Err("wrong worker".into());
                }
            }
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
    if let Some((handle, digest)) = recovery {
        if let Some(seq) = sequence {
            tx.execute("INSERT OR REPLACE INTO worker_recovery(handle,sequence,digest,job) VALUES(?,?,?,?)",(handle,seq,digest,result["id"].as_u64())).map_err(storage)?;
        } else if let Some((_, _, outcome)) = target {
            tx.execute(
                "UPDATE worker_recovery SET outcome=?,receipt=? WHERE handle=?",
                (outcome, result.to_string(), handle),
            )
            .map_err(storage)?;
        }
    }
    tx.commit().map_err(storage)?;
    Ok(result)
}
