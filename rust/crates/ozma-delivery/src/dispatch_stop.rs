//! Fenced cancellation of one remote maintenance dispatch.
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior::Immediate};
use serde_json::{json, Value};
use std::{path::Path, time::Duration};

const KEY: &str = "name=?1 AND workspace=?2 AND pin=?3 AND binding=?4";

fn storage(_: rusqlite::Error) -> String {
    "dispatch storage unavailable".into()
}

fn valid_cancelled(v: &Value, descriptor: &Value) -> bool {
    v.as_object().is_some_and(|m| m.len() == 6)
        && v["schema"] == "org.ozma.maintenance-cancellation/1"
        && v["provider"] == "remote-ledger"
        && v["id"] == descriptor["id"]
        && v["status"] == "cancelled"
        && v["cancelledAtMs"].as_i64().is_some_and(|n| n > 0)
        && v["reference"].as_str().is_some_and(|s| !s.is_empty())
}

/// Run a remote stop command. `args` begins after `dispatch stop-remote`.
pub fn run(args: &[String]) -> Result<(), String> {
    let root = args.first().ok_or("missing root")?;
    if root.is_empty() || root.starts_with("--") {
        return Err("invalid root".into());
    }
    let mut principal = None;
    let mut workspace = None;
    let mut binding = None;
    let mut pin = None;
    let mut remote_config = None;
    let mut job = None;
    let mut revision = None;
    let mut i = 1;
    while i < args.len() {
        let option = args[i].as_str();
        let value = args
            .get(i + 1)
            .ok_or_else(|| format!("missing value for {option}"))?;
        if value.is_empty() || value.starts_with("--") {
            return Err(format!("invalid value for {option}"));
        }
        macro_rules! set_text {
            ($slot:expr) => {{
                if $slot.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                $slot = Some(value.as_str());
            }};
        }
        match option {
            "--principal" => set_text!(principal),
            "--workspace" => set_text!(workspace),
            "--binding" => set_text!(binding),
            "--pin" => set_text!(pin),
            "--remote" => set_text!(remote_config),
            "--id" => {
                if job.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                job = Some(value.parse::<u64>().map_err(|_| "invalid --id")?);
            }
            "--revision" => {
                if revision.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                revision = Some(value.parse::<u64>().map_err(|_| "invalid --revision")?);
            }
            _ => return Err(format!("unknown option: {option}")),
        }
        i += 2;
    }
    let principal = principal.ok_or("missing --principal")?;
    let workspace = workspace.ok_or("missing --workspace")?;
    let binding = binding.ok_or("missing --binding")?;
    let pin = pin.ok_or("missing --pin")?;
    let config = Path::new(remote_config.ok_or("missing --remote")?);
    let job = job.filter(|n| *n > 0).ok_or("invalid --id")?;
    let revision = revision.ok_or("missing --revision")?;
    if pin.len() != 64
        || !pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    {
        return Err("invalid --pin".into());
    }

    let scope = [principal, workspace, binding];
    let mut db = Connection::open_with_flags(root_path(root), OpenFlags::SQLITE_OPEN_READ_WRITE)
        .map_err(storage)?;
    db.busy_timeout(Duration::from_secs(3)).map_err(storage)?;
    let tx = db.transaction_with_behavior(Immediate).map_err(storage)?;
    crate::dispatch::authorize(&tx, scope, pin, "execute")?;
    let policy = crate::dispatch::authorize(&tx, scope, pin, "control")?;
    if policy["provider"] != "remote-ledger" {
        return Err("remote cancellation denied".into());
    }
    let op: String = tx.query_row(
        &format!("SELECT operation_id FROM maintenance_jobs JOIN dispatch_records USING(name,workspace,pin,binding,id) WHERE {KEY} AND id=?5 AND revision=?6 AND state IN ('running','unknown')"),
        (principal, workspace, pin, binding, job, revision), |r| r.get(0),
    ).optional().map_err(storage)?.ok_or("stale cancellation")?;
    tx.commit().map_err(storage)?;
    let capacity = policy["receiptCapacity"]
        .as_u64()
        .ok_or("invalid dispatch policy")?;
    let remote = crate::dispatch_remote::Remote::open(config, "remote-ledger", pin, capacity)?;
    let descriptor = json!({"schema":"org.ozma.maintenance-operation/1","provider":"remote-ledger","operation":policy["operation"],"evidence":policy["evidence"],"id":op,"job":job,"pin":pin});
    crate::dispatch::bind(&mut db, scope, pin, &remote)?;
    crate::dispatch::authorize(&db, scope, pin, "control")?;
    let receipt = remote.cancel(&descriptor)?;
    let state = if valid_cancelled(&receipt, &descriptor) {
        "cancelled"
    } else if receipt["status"] == "accepted" {
        "completed"
    } else {
        return Err("invalid decision".into());
    };
    let tx = db.transaction_with_behavior(Immediate).map_err(storage)?;
    crate::dispatch::authorize(&tx, scope, pin, "execute")?;
    let current_policy = crate::dispatch::authorize(&tx, scope, pin, "control")?;
    if current_policy != policy {
        return Err("changed job".into());
    }
    let current: Option<String> = tx.query_row(
        &format!("SELECT operation_id FROM maintenance_jobs JOIN dispatch_records USING(name,workspace,pin,binding,id) WHERE {KEY} AND id=?5 AND revision=?6 AND state IN ('running','unknown')"),
        (principal, workspace, pin, binding, job, revision), |r| r.get(0),
    ).optional().map_err(storage)?;
    if current.as_deref() != Some(op.as_str()) {
        return Err("changed job".into());
    }
    tx.execute(&format!("UPDATE maintenance_jobs SET state=?6,deadline=NULL,finished=CAST(strftime('%s','now') AS INTEGER)*1000 WHERE {KEY} AND id=?5"), (principal, workspace, pin, binding, job, state)).map_err(storage)?;
    tx.execute(
        &format!("UPDATE dispatch_records SET receipt=?6 WHERE {KEY} AND id=?5"),
        (principal, workspace, pin, binding, job, receipt.to_string()),
    )
    .map_err(storage)?;
    tx.commit().map_err(storage)?;
    println!("{}", json!({"id":job,"state":state,"receipt":receipt}));
    Ok(())
}

fn root_path(root: &str) -> std::path::PathBuf {
    Path::new(root).join("host.sqlite")
}
