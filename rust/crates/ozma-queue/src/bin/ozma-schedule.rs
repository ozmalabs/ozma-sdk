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
    let fields: &[&str] = match request.operation.as_str() {
        "create" => &[
            "id",
            "channel",
            "body",
            "interval_ns",
            "start_ns",
            "grace_ns",
            "single_flight",
        ],
        "report-create" => &[
            "id",
            "route",
            "generation",
            "text",
            "interval_ns",
            "start_ns",
        ],
        "tick" => &["limit"],
        "activate" => &[],
        _ => &["id"],
    };
    if request
        .args
        .as_object()
        .is_none_or(|obj| obj.keys().any(|k| !fields.contains(&k.as_str())))
    {
        return Err(400);
    }
    match request.operation.as_str() {
        "create" | "pause" | "resume" | "cancel" | "tick" => {
            ozma_queue::schedule::dispatch(db, &request.operation, &request.args)
        }
        "report-create" | "report-pause" | "report-resume" | "report-cancel" | "activate" => {
            ozma_queue::recurring::dispatch(db, &request.operation, &request.args)
        }
        _ => Err(400),
    }
}

fn open_db(path: &std::ffi::OsStr, create: bool) -> Result<Connection, u16> {
    let db = if create {
        Connection::open(path)
    } else {
        Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE)
    }
    .map_err(|_| 503u16)?;
    db.busy_timeout(std::time::Duration::from_secs(3))
        .map_err(|_| 503u16)?;
    Ok(db)
}

fn run() -> Result<Value, u16> {
    let argv: Vec<_> = std::env::args_os().collect();
    if argv.len() < 2 || argv.len() > 3 {
        return Err(400);
    }
    let mode = if argv.len() == 3 {
        argv[2].to_str().ok_or(400u16)?
    } else {
        ""
    };
    if !mode.is_empty() && mode != "--init" && mode != "--activate" {
        return Err(400);
    }
    let mut db = open_db(&argv[1], mode == "--init")?;
    if mode == "--init" {
        ozma_queue::schema::migrate(&mut db).map_err(|_| 503u16)?;
        ozma_queue::actions::migrate(&mut db).map_err(|_| 503u16)?;
        ozma_queue::schedule::migrate(&mut db).map_err(|_| 503u16)?;
        ozma_queue::recurring::migrate(&mut db).map_err(|_| 503u16)?;
        return Ok(json!({}));
    }
    if mode == "--activate" {
        let args = json!({});
        let tick = ozma_queue::schedule::dispatch(&mut db, "tick", &args)?;
        let activate = ozma_queue::recurring::dispatch(&mut db, "activate", &args)?;
        return Ok(json!({"tick":tick,"activate":activate}));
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
    let result = run();
    let (status, body) = match result {
        Ok(body) => (200, body),
        Err(status) => (status, json!({})),
    };
    let _ = writeln!(io::stdout(), "{}", json!({"status":status,"body":body}));
    if std::env::args_os().nth(2).as_deref() == Some(std::ffi::OsStr::new("--activate"))
        && status != 200
    {
        std::process::exit(1);
    }
}
