use ozma_queue::actions::now as now_ns;
use rusqlite::{params, OptionalExtension};
use serde_json::{json, Value};

pub fn invoke(
    db: &mut rusqlite::Connection,
    user: &str,
    pin: &str,
    op: &str,
    args: &Value,
) -> Result<Value, u16> {
    let overview = op == "overview";
    let tx = db
        .transaction_with_behavior(if overview {
            rusqlite::TransactionBehavior::Deferred
        } else {
            rusqlite::TransactionBehavior::Immediate
        })
        .map_err(|_| 503u16)?;
    if ozma_authority::granted_pin(&tx, user, "admin", "admin")?.as_deref() != Some(pin) {
        return Err(403);
    }
    if user == "guest" {
        return Err(403);
    }
    let policy: Option<(i64, i64, i64)> = tx
        .query_row(
            "SELECT queue,schedule,reconcile FROM admin_policy WHERE name=? AND pin=?",
            [user, pin],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()
        .map_err(|_| 503u16)?;
    let grants = policy.unwrap_or((0, 0, 0));
    let (permission, target, mutating) = match op {
        "overview" => (None, String::new(), false),
        "pause" | "resume" | "cancel" | "reorder" => (
            Some(("queue", grants.0)),
            if op == "reorder" {
                "admin:jobs".into()
            } else {
                string_arg(args, "id")?.to_owned()
            },
            true,
        ),
        "schedule-create" | "schedule-pause" | "schedule-resume" | "schedule-cancel" => (
            Some(("schedule", grants.1)),
            string_arg(args, "id")?.to_owned(),
            true,
        ),
        "reconcile" => (
            Some(("reconcile", grants.2)),
            string_arg(args, "id")?.to_owned(),
            true,
        ),
        _ => return Err(400),
    };
    if permission.is_some_and(|(_, v)| v == 0) {
        return Err(403);
    }
    match op {
        "overview" => exact(args, &[])?,
        "pause" | "resume" | "cancel" => {
            exact(args, &["id", "epoch"])?;
            let id = string_arg(args, "id")?;
            let epoch = int_arg(args, "epoch")?;
            let paused:bool=tx.query_row("SELECT paused FROM ozmaqueue WHERE channel='admin:jobs' AND id=? AND control_epoch=? AND status IN ('ready','leased','running')",params![id,epoch],|r|r.get(0)).optional().map_err(|_|503u16)?.ok_or(409u16)?;
            if op == "pause" && paused || op == "resume" && !paused {
                return Err(409);
            }
            ozma_queue::control::control_tx(&tx, "admin:jobs", op, args)?;
        }
        "reorder" => {
            exact(args, &["expected", "order"])?;
            args["order"]
                .as_array()
                .filter(|a| !a.is_empty() && a.len() <= 100)
                .ok_or(400u16)?;
            let mut request = args.clone();
            request["interrupt"] = json!(true);
            ozma_queue::control::control_tx(&tx, "admin:jobs", op, &request)?;
        }
        "schedule-create" => {
            exact(args, &["id", "interval"])?;
            let id = string_arg(args, "id")?;
            if id.len() > 80
                || !id
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            {
                return Err(400);
            }
            let interval = int_arg(args, "interval")?;
            if !(30..=31536000).contains(&interval) {
                return Err(400);
            }
            let now = now_ns()?;
            let ns = interval * 1_000_000_000;
            if tx.execute("INSERT INTO ozma_schedules(id,channel,body,single_flight,anchor_ns,next_ns,interval_ns,grace_ns) VALUES(?1,'admin:jobs',X'',1,?2,?2,?3,?4) ON CONFLICT(id) DO NOTHING",params![id,now,ns,ns-1]).map_err(|_|503u16)?!=1{return Err(409)}
        }
        "schedule-pause" | "schedule-resume" | "schedule-cancel" => {
            exact(args, &["id", "expected"])?;
            let expected = args["expected"].as_bool().ok_or(400u16)?;
            if op != "schedule-cancel" && expected == (op == "schedule-pause") {
                return Err(409);
            }
            let changed=tx.execute("UPDATE ozma_schedules SET paused=?,cancelled=? WHERE id=? AND channel='admin:jobs' AND cancelled=0 AND paused=?",params![op=="schedule-pause",op=="schedule-cancel",target,expected]).map_err(|_|503u16)?;
            if changed != 1 {
                return Err(409);
            }
        }
        "reconcile" => {
            exact(args, &["id", "receipt", "outcome", "evidence"])?;
            let seq = int_arg(args, "receipt")?;
            let outcome = string_arg(args, "outcome")?;
            let evidence = string_arg(args, "evidence")?;
            if !matches!(outcome, "finished" | "cancelled" | "ready")
                || evidence.len() > 4096
                || evidence.trim().is_empty()
            {
                return Err(400);
            }
            let n=tx.execute("UPDATE ozma_actions SET token=NULL,evidence=?,actor=?,state=? WHERE action_id=? AND state='uncertain' AND (SELECT max(seq) FROM ozma_action_receipts WHERE action_id=?)=?",params![evidence,user,outcome,target,target,seq]).map_err(|_|503u16)?;
            if n != 1 {
                return Err(409);
            }
        }
        _ => return Err(400),
    }
    if mutating {
        tx.execute(
            "INSERT INTO admin_log(actor,operation,target,at) VALUES(?,?,?,?)",
            params![user, op, target, now_secs()?],
        )
        .map_err(|_| 503u16)?;
    }
    let mut snapshot = crate::admin_view::snapshot(&tx)?;
    snapshot["permissions"] = json!([
        if grants.0 != 0 { Some("queue") } else { None },
        if grants.1 != 0 {
            Some("schedule")
        } else {
            None
        },
        if grants.2 != 0 {
            Some("reconcile")
        } else {
            None
        }
    ]
    .into_iter()
    .flatten()
    .collect::<Vec<_>>());
    // Only disclose dispatch jobs for the authenticated principal's control scope.
    // The view additionally filters each record through dispatch_allowed.
    snapshot["dispatch_jobs"] = crate::admin_view::dispatch_jobs(&tx, user)?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(snapshot)
}
fn exact(a: &Value, keys: &[&str]) -> Result<(), u16> {
    if a.as_object()
        .is_none_or(|o| o.len() != keys.len() || keys.iter().any(|k| !o.contains_key(*k)))
    {
        Err(400)
    } else {
        Ok(())
    }
}
fn string_arg<'a>(a: &'a Value, k: &str) -> Result<&'a str, u16> {
    a.get(k)
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty() && !s.as_bytes().contains(&0))
        .ok_or(400)
}
fn int_arg(a: &Value, k: &str) -> Result<i64, u16> {
    a.get(k).and_then(Value::as_i64).ok_or(400)
}
fn now_secs() -> Result<i64, u16> {
    Ok(now_ns()? / 1_000_000_000)
}
