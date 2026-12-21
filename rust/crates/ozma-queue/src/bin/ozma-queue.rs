use rusqlite::Connection;
use serde_json::{json, Value};
use std::io::{self, Read, Write};

fn integer(v: &Value, key: &str, default: i64) -> Result<i64, u16> {
    match v.get(key) {
        None => Ok(default),
        Some(x) => x.as_i64().ok_or(400u16),
    }
}
fn string<'a>(v: &'a Value, key: &str) -> Result<&'a str, u16> {
    v.get(key).and_then(Value::as_str).ok_or(400u16)
}
fn run(db: &mut Connection, request: Value) -> Result<Value, u16> {
    let obj = request.as_object().ok_or(400u16)?;
    if obj
        .keys()
        .any(|k| !["channel", "operation", "args"].contains(&k.as_str()))
    {
        return Err(400);
    }
    let channel = string(&request, "channel")?;
    if channel.is_empty() || channel.len() > 255 || channel.as_bytes().contains(&0) {
        return Err(400);
    }
    let operation = string(&request, "operation")?;
    let args = request
        .get("args")
        .filter(|v| v.is_object())
        .ok_or(400u16)?;
    let allowed: &[&str] = match operation {
        "claim" => &["seconds"],
        "progress" => &["id", "token", "seconds", "completed", "total", "checkpoint"],
        "settle" => &["id", "token", "success", "delay"],
        "pause" | "resume" | "cancel" | "discard_dead" | "redrive" => &["id"],
        "reorder" => &["order", "expected", "interrupt"],
        "configure" => &["max_bytes", "max_items", "slots"],
        "enqueue" => &["id", "body", "due_ns", "expires_ns"],
        "counts" | "drain" | "retire" => &[],
        _ => return Err(400),
    };
    if args
        .as_object()
        .unwrap()
        .keys()
        .any(|key| !allowed.contains(&key.as_str()))
    {
        return Err(400);
    }
    match operation {
        "claim" => {
            let seconds = integer(args, "seconds", 30)?;
            ozma_queue::worker::claim(db, channel, seconds, 5)
        }
        "progress" => {
            let id = string(args, "id")?;
            let token = string(args, "token")?;
            ozma_queue::worker::progress(db, channel, id, token, args)
        }
        "settle" => {
            let id = string(args, "id")?;
            let token = string(args, "token")?;
            let success = args.get("success").and_then(Value::as_bool).ok_or(400u16)?;
            let delay = integer(args, "delay", 0)?;
            ozma_queue::worker::settle(db, channel, id, token, success, delay, 5)
        }
        "pause" | "resume" | "cancel" | "reorder" => {
            ozma_queue::control::control(db, channel, operation, args)
        }
        "enqueue" | "configure" | "counts" | "drain" | "retire" | "redrive" | "discard_dead" => {
            ozma_queue::admin::admin(db, channel, operation, args)
        }
        _ => Err(400),
    }
}
fn main() {
    let result = (|| -> Result<Value, u16> {
        let argv: Vec<_> = std::env::args_os().collect();
        let path = argv.get(1).ok_or(400u16)?;
        if argv.len() == 3 && argv[2] == "--init" {
            let mut db = Connection::open(path).map_err(|_| 503u16)?;
            ozma_queue::schema::migrate(&mut db).map_err(|_| 503u16)?;
            return Ok(json!({}));
        }
        if argv.len() != 2 {
            return Err(400u16);
        }
        let mut input = Vec::new();
        io::stdin()
            .take(1_048_577)
            .read_to_end(&mut input)
            .map_err(|_| 400u16)?;
        if input.len() > 1_048_576 {
            return Err(400u16);
        }
        let request: Value = serde_json::from_slice(&input).map_err(|_| 400u16)?;
        let mut db = Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE)
            .map_err(|_| 503u16)?;
        db.busy_timeout(std::time::Duration::from_secs(3))
            .map_err(|_| 503u16)?;
        run(&mut db, request)
    })();
    let (status, body) = match result {
        Ok(v) => (200, v),
        Err(s) => (s, json!({})),
    };
    let _ = writeln!(io::stdout(), "{}", json!({"status":status,"body":body}));
}
