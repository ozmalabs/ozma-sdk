use rusqlite::Connection;
use serde_json::{json, Value};

/// Run at most one action for a route and generation.
///
/// Already-admitted work is considered before attempting admission, so a process
/// restart does not cause newly admitted work to jump ahead of queued work.
pub fn once(db: &mut Connection, args: &Value) -> Result<Value, u16> {
    let route = args.get("route").and_then(Value::as_str).ok_or(400u16)?;
    let generation = args
        .get("generation")
        .and_then(Value::as_u64)
        .filter(|n| *n > 0)
        .ok_or(400u16)?;
    let generation = i64::try_from(generation).map_err(|_| 400u16)?;
    let now = crate::actions::now()?;

    let ready: Option<String> = db
        .query_row(
            "SELECT a.action_id FROM ozma_actions a JOIN ozma_action_routes r USING(route) WHERE a.route=?1 AND a.generation=?2 AND r.enabled=1 AND a.generation=r.generation AND a.state='ready' AND coalesce(json_extract(a.envelope,'$.due'),0)<=?3 AND coalesce(json_extract(a.envelope,'$.expires'),9223372036854775807)>?3 ORDER BY a.created,a.action_id LIMIT 1",
            (route, generation, now),
            |row| row.get(0),
        )
        .optional()
        .map_err(|_| 503u16)?;

    let action_id = match ready {
        Some(id) => id,
        None => {
            let admitted = crate::admission::dispatch(db, "admit", args)?;
            match admitted {
                Value::Null => return Ok(Value::Null),
                value => value
                    .get("action_id")
                    .and_then(Value::as_str)
                    .map(str::to_owned)
                    .ok_or(503u16)?,
            }
        }
    };

    let lease = crate::execution::dispatch(db, "start", &json!({"action_id": action_id}))?;
    if lease.is_null() {
        return Ok(Value::Null);
    }
    crate::execution::dispatch(db, "execute", &lease)
}

use rusqlite::OptionalExtension;
