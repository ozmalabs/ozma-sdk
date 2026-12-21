use rusqlite::Connection;
use serde_json::{json, Value};

pub fn migrate(db: &mut Connection) -> rusqlite::Result<()> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS ozma_action_routes(route TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,operation TEXT NOT NULL,version TEXT NOT NULL,package TEXT NOT NULL,capability TEXT NOT NULL,resource TEXT NOT NULL,generation INTEGER NOT NULL,enabled INTEGER NOT NULL);\nCREATE TABLE IF NOT EXISTS ozma_actions(action_id TEXT PRIMARY KEY,digest TEXT NOT NULL,route TEXT NOT NULL,generation INTEGER NOT NULL,envelope TEXT NOT NULL,state TEXT NOT NULL,token TEXT,expires INTEGER NOT NULL DEFAULT 0,result TEXT,evidence TEXT,actor TEXT,created INTEGER NOT NULL);\nCREATE TABLE IF NOT EXISTS ozma_action_receipts(seq INTEGER PRIMARY KEY AUTOINCREMENT,action_id TEXT NOT NULL,kind TEXT NOT NULL,actor TEXT NOT NULL,detail TEXT NOT NULL,at INTEGER NOT NULL);\nCREATE TRIGGER IF NOT EXISTS ozma_action_admission_receipt AFTER INSERT ON ozma_actions BEGIN INSERT INTO ozma_action_receipts(action_id,kind,actor,detail,at) VALUES(NEW.action_id,'admitted',coalesce(NEW.actor,''),json_object('evidence',NEW.evidence,'result',NEW.result),CAST(strftime('%s','now') AS INTEGER)*1000000000); END;\nCREATE INDEX IF NOT EXISTS ozma_actions_route_generation_state_created_id ON ozma_actions(route,generation,state,created,action_id);
CREATE INDEX IF NOT EXISTS ozma_action_receipts_action_id_seq ON ozma_action_receipts(action_id,seq);
CREATE TRIGGER IF NOT EXISTS ozma_action_state_receipt AFTER UPDATE OF state ON ozma_actions WHEN OLD.state!=NEW.state BEGIN INSERT INTO ozma_action_receipts(action_id,kind,actor,detail,at) VALUES(NEW.action_id,NEW.state,coalesce(NEW.actor,''),json_object('evidence',NEW.evidence,'result',NEW.result),CAST(strftime('%s','now') AS INTEGER)*1000000000); END;")
}
pub fn now() -> Result<i64, u16> {
    crate::worker::now()
}
pub fn route(db: &mut Connection, op: &str, args: &Value) -> Result<Value, u16> {
    let fields = ["route", "tenant", "principal", "resource"];
    let mut values = Vec::new();
    for k in fields.into_iter().take(if op == "revoke" { 1 } else { 4 }) {
        let s = args.get(k).and_then(Value::as_str).ok_or(400u16)?;
        if s.is_empty() || s.len() > 255 || s.contains('\0') {
            return Err(400);
        }
        if k == "route"
            && (op == "bind"
                && (s.len() > 200
                    || !s
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))))
        {
            return Err(400);
        }
        values.push(s);
    }
    let tx = db
        .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let result = (|| {
        if op == "revoke" {
            tx.execute("UPDATE ozma_action_routes SET enabled=0,generation=generation+1 WHERE route=?1 AND enabled=1",[values[0]]).map_err(|_|503u16)?;
            let g: Option<i64> = tx
                .query_row(
                    "SELECT generation FROM ozma_action_routes WHERE route=?1",
                    [values[0]],
                    |r| r.get(0),
                )
                .optional()
                .map_err(|_| 503u16)?;
            return Ok(json!({"generation":g.unwrap_or(0)}));
        }
        if op != "bind" {
            return Err(400);
        }
        type RouteRow = (
            String,
            String,
            String,
            String,
            String,
            String,
            String,
            i64,
            i64,
        );
        let old:Option<RouteRow>=tx.query_row("SELECT tenant,principal,operation,version,package,capability,resource,generation,enabled FROM ozma_action_routes WHERE route=?1",[values[0]],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?,r.get(6)?,r.get(7)?,r.get(8)?))).optional().map_err(|_|503u16)?;
        let meta = (
            values[1],
            values[2],
            "text.report",
            "1",
            "builtin:text.report:1",
            "report",
            values[3],
        );
        let generation = match old {
            Some((a, b, c, d, e, f, g, n, enabled)) if enabled != 0 => {
                if (
                    a.as_str(),
                    b.as_str(),
                    c.as_str(),
                    d.as_str(),
                    e.as_str(),
                    f.as_str(),
                    g.as_str(),
                ) != meta
                {
                    return Err(409);
                }
                n
            }
            Some(x) => x.7 + 1,
            None => 1,
        };
        tx.execute("INSERT INTO ozma_action_routes VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,1) ON CONFLICT(route) DO UPDATE SET tenant=excluded.tenant,principal=excluded.principal,operation=excluded.operation,version=excluded.version,package=excluded.package,capability=excluded.capability,resource=excluded.resource,generation=excluded.generation,enabled=1",rusqlite::params![values[0],meta.0,meta.1,meta.2,meta.3,meta.4,meta.5,meta.6,generation]).map_err(|_|503u16)?;
        Ok(json!({"generation":generation}))
    })();
    match result {
        Ok(v) => {
            tx.commit().map_err(|_| 503u16)?;
            Ok(v)
        }
        Err(e) => Err(e),
    }
}
use rusqlite::OptionalExtension;
