//! One authorized local provider pass. The owner commits a lease before any
//! provider I/O. Uncertain work can only be reconciled by receipt lookup.
use crate::service_ledger::Ledger;
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior::Immediate};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

const KEY: &str = "name=?1 AND workspace=?2 AND pin=?3 AND binding=?4";
fn storage(_: rusqlite::Error) -> String {
    "dispatch storage unavailable".into()
}
fn nanos() -> Result<u64, String> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "invalid clock".into())
        .map(|d| d.as_nanos() as u64)
}

#[derive(PartialEq)]
struct Policy {
    provider: String,
    pin: String,
    lease: u64,
    retry: u64,
    capacity: u64,
    concurrent: u64,
    batch: u64,
}

pub fn authorize(
    db: &Connection,
    scope: [&str; 3],
    pin: &str,
    role: &str,
) -> Result<Value, String> {
    let raw:String=db.query_row("SELECT policy FROM dispatch_allowed WHERE name=? AND workspace=? AND binding=? AND pin=? AND role=?",[scope[0],scope[1],scope[2],pin,role],|r|r.get(0)).map_err(|_|"dispatch denied")?;
    serde_json::from_str(&raw).map_err(|_| "invalid policy".into())
}
fn authority(db: &Connection, scope: [&str; 3]) -> Result<Policy, String> {
    let (pin,lease,retry,raw):(String,u64,u64,String)=db.query_row(
        "SELECT pin,lease_ms,retry_ms,policy FROM dispatch_allowed WHERE role='execute' AND name=? AND workspace=? AND binding=?",scope,
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional().map_err(storage)?.ok_or("dispatch execution denied")?;
    let p: Value = serde_json::from_str(&raw).map_err(|_| "invalid policy")?;
    if p["schema"] != "org.ozma.maintenance-dispatch/1"
        || !matches!(
            p["provider"].as_str(),
            Some("local-ledger" | "remote-ledger" | "ozagia-console")
        )
        || p["operation"] != "record-service-request"
        || p["evidence"] != "accepted"
        || !(1000..=300000).contains(&lease)
        || !(1000..=86400000).contains(&retry)
    {
        return Err("incompatible dispatch policy".into());
    }
    let bound = |field: &str, max: u64| {
        p[field]
            .as_u64()
            .filter(|n| (1..=max).contains(n))
            .ok_or("invalid dispatch limit")
    };
    Ok(Policy {
        provider: p["provider"].as_str().unwrap().to_owned(),
        pin,
        lease,
        retry,
        capacity: bound("receiptCapacity", 1024)?,
        concurrent: bound("maxConcurrent", 8)?,
        batch: bound("maxPerRun", 16)?,
    })
}

fn valid(receipt: &Value, id: &str, provider: &str) -> bool {
    receipt.as_object().is_some_and(|v| v.len() == 6)
        && receipt["schema"] == "org.ozma.maintenance-receipt/1"
        && receipt["provider"] == provider
        && receipt["id"] == id
        && receipt["status"] == "accepted"
        && receipt["reference"]
            .as_str()
            .is_some_and(|s| (1..=128).contains(&s.len()))
        && receipt["acceptedAtMs"].as_i64().is_some_and(|t| t > 0)
}

pub fn bind(
    db: &mut Connection,
    scope: [&str; 3],
    pin: &str,
    remote: &crate::dispatch_remote::Remote,
) -> Result<(), String> {
    let tx = db.transaction_with_behavior(Immediate).map_err(storage)?;
    if authority(&tx, scope)?.pin != pin {
        return Err("changed authority".into());
    }
    tx.execute("CREATE TABLE IF NOT EXISTS dispatch_installations(name TEXT,workspace TEXT,pin TEXT,binding TEXT,installation TEXT NOT NULL,PRIMARY KEY(name,workspace,pin,binding)) WITHOUT ROWID",[]).map_err(storage)?;
    tx.execute(
        "INSERT OR IGNORE INTO dispatch_installations VALUES(?,?,?,?,?)",
        [scope[0], scope[1], pin, scope[2], &remote.installation],
    )
    .map_err(storage)?;
    let saved: String = tx
        .query_row(
            &format!("SELECT installation FROM dispatch_installations WHERE {KEY}"),
            [scope[0], scope[1], pin, scope[2]],
            |r| r.get(0),
        )
        .map_err(storage)?;
    if saved != remote.installation {
        return Err("provider installation changed".into());
    }
    tx.commit().map_err(storage)
}

fn pass(
    db: &mut Connection,
    scope: [&str; 3],
    policy: &Policy,
    path: &Path,
) -> Result<Value, String> {
    let [user, app, binding] = scope;
    let pin = policy.pin.as_str();
    let key = [user, app, pin, binding];
    let mut ledger = if policy.provider == "local-ledger" {
        Some(Ledger::open(path, policy.capacity)?)
    } else {
        None
    };
    let remote = if ledger.is_none() {
        Some(crate::dispatch_remote::Remote::open(
            path,
            &policy.provider,
            pin,
            policy.capacity,
        )?)
    } else {
        None
    };
    let mut results = Vec::new();
    let mut previous = 0u64;
    let mut budget = remote.as_ref().and_then(|r| r.remaining);
    if let Some(r) = remote
        .as_ref()
        .filter(|_| policy.provider == "remote-ledger")
    {
        bind(db, scope, pin, r)?;
    }
    for _ in 0..policy.batch {
        let tx = db.transaction_with_behavior(Immediate).map_err(storage)?;
        if &authority(&tx, scope)? != policy {
            return Err("dispatch scope changed".into());
        }
        let now = nanos()? / 1_000_000;
        tx.execute(&format!("UPDATE maintenance_jobs SET state='unknown',deadline=NULL WHERE {KEY} AND state='running' AND deadline<=?5"),(user,app,pin,binding,now)).map_err(storage)?;
        let active: u64 = tx
            .query_row(
                &format!("SELECT count(*) FROM maintenance_jobs WHERE {KEY} AND state='running'"),
                key,
                |r| r.get(0),
            )
            .map_err(storage)?;
        if active >= policy.concurrent {
            tx.commit().map_err(storage)?;
            break;
        }
        let next=tx.query_row(&format!("SELECT id,state='unknown',operation_id,revision FROM maintenance_jobs JOIN dispatch_records USING(name,workspace,pin,binding,id)
            WHERE {KEY} AND id>?5 AND (state='unknown' OR (state='pending' AND ?7)) AND available<=?6 ORDER BY id LIMIT 1"),
            (user,app,pin,binding,previous,now,budget!=Some(0)),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,bool>(1)?,r.get::<_,String>(2)?,r.get::<_,u64>(3)?))).optional().map_err(storage)?;
        let Some((id, unknown, op, revision)) = next else {
            tx.commit().map_err(storage)?;
            break;
        };
        previous = id;
        let deadline = now + policy.lease;
        tx.execute(&format!("UPDATE maintenance_jobs SET state='running',deadline=?6,attempt=attempt+?7 WHERE {KEY} AND id=?5"),(user,app,pin,binding,id,deadline,!unknown)).map_err(storage)?;
        tx.commit().map_err(storage)?;
        let descriptor = json!({"schema":"org.ozma.maintenance-operation/1","operation":"record-service-request","provider":policy.provider,"evidence":"accepted","pin":pin,"job":id,"id":op});
        let lookup = match &remote {
            Some(r) if unknown => r.recover(&descriptor),
            Some(r) => r.lookup(&descriptor),
            None => ledger.as_ref().unwrap().lookup(&descriptor),
        };
        let result = match lookup {
            Ok(None) if !unknown => {
                if &authority(db, scope)? != policy || nanos()? / 1_000_000 >= deadline {
                    return Err("expired dispatch authority or lease".into());
                }
                budget = budget.map(|n| n.saturating_sub(1));
                match &remote {
                    Some(r) => r.submit(&descriptor),
                    None => ledger.as_mut().unwrap().submit(&descriptor),
                }
                .map(Some)
            }
            other => other,
        };
        let (state, receipt) = match result {
            Ok(Some(r)) if policy.provider == "remote-ledger" && r["status"] == "cancelled" => {
                ("cancelled", r)
            }
            Ok(Some(r)) if valid(&r, &op, &policy.provider) => ("completed", r),
            Err(e) if !unknown && e == "full" => ("failed", Value::Null),
            _ => ("unknown", Value::Null),
        };
        let tx = db.transaction_with_behavior(Immediate).map_err(storage)?;
        if &authority(&tx, scope)? != policy {
            return Err("dispatch scope changed".into());
        }
        let end = nanos()? / 1_000_000;
        let changed=tx.execute(&format!("UPDATE maintenance_jobs SET state=?6,deadline=NULL,finished=?7,available=?8 WHERE {KEY} AND id=?5 AND state='running' AND deadline>?9
            AND EXISTS(SELECT 1 FROM dispatch_records WHERE {KEY} AND id=?5 AND revision=?10)"),
            (user,app,pin,binding,id,state,(state!="unknown").then_some(end),if state=="completed"{end}else{end+policy.retry},end,revision+1)).map_err(storage)?;
        if changed != 1 {
            return Err("stale dispatch attempt".into());
        }
        if state == "completed" || state == "cancelled" {
            tx.execute(
                &format!("UPDATE dispatch_records SET receipt=?6 WHERE {KEY} AND id=?5"),
                (user, app, pin, binding, id, receipt.to_string()),
            )
            .map_err(storage)?;
        }
        tx.commit().map_err(storage)?;
        results.push(json!({"id":id,"state":state,"receipt":receipt}));
    }
    Ok(Value::Array(results))
}

pub fn execute(
    root: &Path,
    scope: [&str; 3],
    ledger: &Path,
    kind: &str,
    due: bool,
) -> Result<Value, String> {
    let mut db =
        Connection::open_with_flags(root.join("host.sqlite"), OpenFlags::SQLITE_OPEN_READ_WRITE)
            .map_err(storage)?;
    db.busy_timeout(Duration::from_secs(3)).map_err(storage)?;
    let policy = authority(&db, scope)?;
    if policy.provider != kind {
        return Err("incompatible provider".into());
    }
    if !due {
        return pass(&mut db, scope, &policy, ledger);
    }
    // Match delta_scheduler.Schedule's key, units, skipped intervals and lease fence.
    let fields = [scope[0], scope[1], scope[2], &policy.pin];
    let encoded = fields.map(|s| json!(s).to_string()).join(", ");
    let name = format!("{:x}", Sha256::digest(format!("[{encoded}]")));
    let mut schedule = Connection::open(root.join("dispatch-schedule.sqlite")).map_err(storage)?;
    schedule
        .busy_timeout(Duration::from_secs(3))
        .map_err(storage)?;
    let tx = schedule
        .transaction_with_behavior(Immediate)
        .map_err(storage)?;
    tx.execute("CREATE TABLE IF NOT EXISTS schedule(name TEXT PRIMARY KEY,interval_ns INTEGER NOT NULL,next_due_ns INTEGER NOT NULL,claim TEXT,claim_until_ns INTEGER)",[]).map_err(storage)?;
    let now = nanos()?;
    let interval = policy.retry * 1_000_000;
    tx.execute("INSERT INTO schedule(name,interval_ns,next_due_ns) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET interval_ns=excluded.interval_ns",(&name,interval,now)).map_err(storage)?;
    let claim=tx.query_row("UPDATE schedule SET claim=lower(hex(randomblob(16))),claim_until_ns=?3 WHERE name=?1 AND next_due_ns<=?2 AND (claim IS NULL OR claim_until_ns<=?2) RETURNING claim,next_due_ns",(&name,now,now+policy.lease*policy.batch*1_000_000),|r|Ok((r.get::<_,String>(0)?,r.get::<_,u64>(1)?))).optional().map_err(storage)?;
    tx.commit().map_err(storage)?;
    let Some((token, start)) = claim else {
        return Ok(json!([]));
    };
    let result = pass(&mut db, scope, &policy, ledger);
    let end = nanos()?;
    let next = start + ((now.max(end) - start) / interval + 1) * interval;
    if schedule.execute("UPDATE schedule SET next_due_ns=?,claim=NULL,claim_until_ns=NULL WHERE name=? AND claim=? AND claim_until_ns>?",(next,name,token,end)).map_err(storage)?!=1{return Err("schedule lease expired; inspect queue".into())}
    result
}
