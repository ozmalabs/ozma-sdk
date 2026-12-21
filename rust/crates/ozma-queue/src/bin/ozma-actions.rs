use rusqlite::Connection;
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, Read, Write};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    operation: String,
    args: Value,
}

fn dispatch(db: &mut Connection, request: Request) -> Result<Value, u16> {
    let allowed: &[&str] = match request.operation.as_str() {
        "bind" => &["route", "tenant", "principal", "resource"],
        "revoke" => &["route"],
        "submit" => &[
            "action_id",
            "route",
            "generation",
            "payload",
            "due",
            "expires",
        ],
        "admit" | "run-once" => &["route", "generation"],
        "start" => &["action_id", "seconds"],
        "renew" => &["action_id", "token", "route", "expires", "seconds"],
        "execute" => &["action_id", "token", "route", "expires"],
        "state" => &["action_id"],
        "recover" => &[],
        "cancel" => &["action_id", "actor"],
        "reconcile" => &["action_id", "actor", "outcome", "evidence"],
        _ => return Err(400),
    };
    let args = request.args.as_object().ok_or(400u16)?;
    if args.keys().any(|key| !allowed.contains(&key.as_str())) {
        return Err(400);
    }
    match request.operation.as_str() {
        "bind" | "revoke" => ozma_queue::actions::route(db, &request.operation, &request.args),
        "submit" | "admit" => {
            ozma_queue::admission::dispatch(db, &request.operation, &request.args)
        }
        "start" | "renew" | "execute" | "state" | "recover" | "cancel" | "reconcile" => {
            ozma_queue::execution::dispatch(db, &request.operation, &request.args)
        }
        "run-once" => ozma_queue::pump::once(db, &request.args),
        _ => Err(400),
    }
}

fn run() -> Result<Value, u16> {
    let argv: Vec<_> = std::env::args_os().collect();
    if argv.len() < 2 || argv.len() > 3 {
        return Err(400);
    }
    let init = argv.len() == 3 && argv[2] == "--init";
    if argv.len() == 3 && !init {
        return Err(400);
    }
    let mut db = if init {
        Connection::open(&argv[1])
    } else {
        Connection::open_with_flags(&argv[1], rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE)
    }
    .map_err(|_| 503u16)?;
    db.busy_timeout(std::time::Duration::from_secs(3))
        .map_err(|_| 503u16)?;
    if init {
        ozma_queue::schema::migrate(&mut db).map_err(|_| 503u16)?;
        ozma_queue::actions::migrate(&mut db).map_err(|_| 503u16)?;
        return Ok(json!({}));
    }
    let mut input = Vec::new();
    io::stdin()
        .take(1_048_577)
        .read_to_end(&mut input)
        .map_err(|_| 400u16)?;
    if input.len() > 1_048_576 {
        return Err(400);
    }
    let request: Request = serde_json::from_slice::<ozma_broker_contracts::StrictJson>(&input)
        .map_err(|_| 400u16)
        .and_then(|strict| serde_json::from_value(strict.0).map_err(|_| 400u16))?;
    dispatch(&mut db, request)
}

fn main() {
    let (status, body) = match run() {
        Ok(body) => (200, body),
        Err(status) => (status, json!({})),
    };
    let _ = writeln!(io::stdout(), "{}", json!({"status":status,"body":body}));
}
