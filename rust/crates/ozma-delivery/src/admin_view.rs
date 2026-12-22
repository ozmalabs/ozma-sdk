use rusqlite::Connection;
use serde_json::{json, Value};

/// A deliberately metadata-only view for an already-authorized administrator.
pub fn snapshot(db: &Connection) -> Result<Value, u16> {
    build(db).map_err(|_| 503)
}

fn build(db: &Connection) -> rusqlite::Result<Value> {
    let apps = collect(db, "SELECT id,title,kind,pin,(SELECT count(*) FROM grants g WHERE g.app=a.id) FROM apps a ORDER BY id LIMIT 100", |r| Ok(json!({"id":r.get::<_,String>(0)?,"title":r.get::<_,String>(1)?,"kind":r.get::<_,String>(2)?,"pin":r.get::<_,String>(3)?,"grants":r.get::<_,i64>(4)?})))?;
    let grants = collect(
        db,
        "SELECT name,app,coalesce(capability,'View only') FROM grants ORDER BY name,app LIMIT 100",
        |r| {
            Ok(
                json!({"user":r.get::<_,String>(0)?,"app":r.get::<_,String>(1)?,"capability":r.get::<_,String>(2)?}),
            )
        },
    )?;
    let channels = collect(db, "SELECT q.channel,coalesce(p.state,'active'),coalesce(c.paused,0) FROM (SELECT DISTINCT channel FROM ozmaqueue) q LEFT JOIN ozmaqueue_policy p USING(channel) LEFT JOIN ozmaqueue_controls c USING(channel) ORDER BY q.channel LIMIT 100", |r| Ok(json!({"channel":r.get::<_,String>(0)?,"active":r.get::<_,String>(1)?=="active","paused":r.get::<_,i64>(2)?!=0})))?;
    let mut items = collect(db, "SELECT id,status,paused,control_epoch,attempts,completed,total,checkpoint IS NOT NULL,yield_requested FROM ozmaqueue WHERE channel='admin:jobs' AND status IN ('ready','leased','running') ORDER BY CASE WHEN (SELECT manual FROM ozmaqueue_controls WHERE channel='admin:jobs')=1 THEN coalesce(position,seq) ELSE status='ready' END,ready,seq LIMIT 101", |r| Ok(json!({"id":r.get::<_,String>(0)?,"status":r.get::<_,String>(1)?,"paused":r.get::<_,i64>(2)?!=0,"epoch":r.get::<_,i64>(3)?,"attempts":r.get::<_,i64>(4)?,"completed":r.get::<_,i64>(5)?,"total":r.get::<_,Option<i64>>(6)?,"checkpoint":r.get::<_,bool>(7)?,"yield_requested":r.get::<_,i64>(8)?!=0})))?;
    let more = items.len() > 100;
    if more {
        items.truncate(100);
    }
    let schedules=collect(db,"SELECT id,channel,paused,cancelled,next_ns,interval_ns FROM ozma_schedules WHERE channel='admin:jobs' ORDER BY next_ns DESC,id LIMIT 100",|r|Ok(json!({"id":r.get::<_,String>(0)?,"channel":r.get::<_,String>(1)?,"paused":r.get::<_,i64>(2)?!=0,"cancelled":r.get::<_,i64>(3)?!=0,"next":r.get::<_,i64>(4)?/1_000_000_000,"interval":r.get::<_,i64>(5)?/1_000_000_000})))?;
    let actions = collect(
        db,
        "SELECT a.action_id,a.route,a.state,a.generation,a.created/1000000000,
        (SELECT max(seq) FROM ozma_action_receipts x WHERE x.action_id=a.action_id)
        FROM ozma_actions a ORDER BY a.created DESC,a.action_id DESC LIMIT 100",
        |r| {
            Ok(json!({
            "id":r.get::<_,String>(0)?,"route":r.get::<_,String>(1)?,"state":r.get::<_,String>(2)?,
            "generation":r.get::<_,i64>(3)?,"created":r.get::<_,i64>(4)?,"receipt":r.get::<_,Option<i64>>(5)?}))
        },
    )?;
    let routes=collect(db,"SELECT route,generation,enabled,principal,operation,capability,resource FROM ozma_action_routes ORDER BY generation DESC,route LIMIT 100",|r|Ok(json!({"route":r.get::<_,String>(0)?,"generation":r.get::<_,i64>(1)?,"enabled":r.get::<_,bool>(2)?,"principal":r.get::<_,String>(3)?,"operation":r.get::<_,String>(4)?,"capability":r.get::<_,String>(5)?,"resource":r.get::<_,String>(6)?})))?;
    // Provider queue details are optional so older installations without the
    // maintenance schema continue to produce a valid snapshot.
    let provider_overview = if table_exists(db, "maintenance_jobs")?
        && table_exists(db, "dispatch_records")?
        && table_exists(db, "dispatch_policy")?
    {
        let queues = collect(db, "SELECT j.workspace,j.binding,json_extract(p.policy,'$.provider'),j.state,count(*) FROM maintenance_jobs j JOIN dispatch_records r USING(name,workspace,pin,binding,id) JOIN dispatch_policy p USING(workspace,pin,binding) GROUP BY 1,2,3,4 ORDER BY 1,2,3,4 LIMIT 100", |r| Ok(json!({"workspace":r.get::<_,String>(0)?,"binding":r.get::<_,String>(1)?,"provider":r.get::<_,String>(2)?,"state":r.get::<_,String>(3)?,"count":r.get::<_,i64>(4)?})))?;
        let workers = if table_exists(db, "worker_credentials")? {
            collect(db, "SELECT workspace,binding,count(*) FROM worker_credentials WHERE expires>unixepoch() GROUP BY workspace,binding ORDER BY workspace,binding LIMIT 100", |r| Ok(json!({"workspace":r.get::<_,String>(0)?,"binding":r.get::<_,String>(1)?,"active":r.get::<_,i64>(2)?})))?
        } else {
            Vec::new()
        };
        let receipts = collect(db, "SELECT workspace,binding,count(*) FROM dispatch_records WHERE receipt IS NOT NULL GROUP BY workspace,binding ORDER BY workspace,binding LIMIT 100", |r| Ok(json!({"workspace":r.get::<_,String>(0)?,"binding":r.get::<_,String>(1)?,"count":r.get::<_,i64>(2)?})))?;
        if queues.is_empty() && workers.is_empty() && receipts.is_empty() {
            None
        } else {
            Some(json!({"queues":queues,"workers":workers,"receipts":receipts}))
        }
    } else {
        None
    };
    let audit = collect(
        db,
        "SELECT actor,operation,target,at FROM admin_log ORDER BY seq DESC LIMIT 100",
        |r| {
            Ok(
                json!({"actor":r.get::<_,String>(0)?,"operation":r.get::<_,String>(1)?,"target":r.get::<_,String>(2)?,"at":r.get::<_,i64>(3)?}),
            )
        },
    )?;
    let (db_bytes,): (i64,) = db.query_row(
        "SELECT page_count*page_size FROM pragma_page_count(),pragma_page_size()",
        [],
        |r| Ok((r.get(0)?,)),
    )?;
    let (rss, threads) = proc_metrics();
    let leases: i64 = db.query_row(
        "SELECT count(*) FROM ozmaqueue WHERE status IN ('leased','running') AND ready>unixepoch('subsec')*1e9 AND (expires_ns IS NULL OR expires_ns>unixepoch('subsec')*1e9)",
        [],
        |r| r.get(0),
    )?;
    Ok({
        let mut value = json!({"apps":apps,"grants":grants,"channels":channels,"items":items,"more":more,"schedules":schedules,"actions":actions,"routes":routes,"audit":audit,"metrics":{"rss_kib":rss,"threads":threads,"db_bytes":db_bytes,"active_leases":leases}});
        if table_exists(db, "dispatch_installations")? {
            let installations=collect(db,"SELECT workspace,binding,installation,pin,count(*) FROM dispatch_installations GROUP BY 1,2,3,4 ORDER BY 1,2,3 LIMIT 100",|r|Ok(json!({"workspace":r.get::<_,String>(0)?,"binding":r.get::<_,String>(1)?,"installation":r.get::<_,String>(2)?,"pin":r.get::<_,String>(3)?,"scopes":r.get::<_,u64>(4)?})))?;
            if !installations.is_empty() {
                value["provider_installations"] = json!(installations);
            }
        }
        if let Some(overview) = provider_overview {
            value["provider_overview"] = overview;
        }
        value
    })
}
/// Metadata-only dispatch rows for scopes this principal can control.
pub fn dispatch_jobs(db: &Connection, principal: &str) -> Result<Value, u16> {
    if !table_exists(db, "maintenance_jobs").map_err(|_| 503u16)?
        || !table_exists(db, "dispatch_records").map_err(|_| 503u16)?
        || !table_exists(db, "dispatch_allowed").map_err(|_| 503u16)?
        || !table_exists(db, "dispatch_policy").map_err(|_| 503u16)?
    {
        return Ok(json!([]));
    }
    let mut stmt = db.prepare("SELECT j.workspace,j.binding,j.pin,j.id,j.state,j.attempt,r.revision,(r.receipt IS NOT NULL),json_extract(p.policy,'$.provider') FROM maintenance_jobs j JOIN dispatch_records r USING(name,workspace,pin,binding,id) JOIN dispatch_policy p USING(workspace,pin,binding) WHERE j.name=?1 AND EXISTS(SELECT 1 FROM dispatch_allowed a WHERE a.name=j.name AND a.workspace=j.workspace AND a.pin=j.pin AND a.binding=j.binding AND a.role='control') ORDER BY j.id DESC LIMIT 100").map_err(|_| 503u16)?;
    let rows = stmt.query_map([principal], |r| Ok(json!({"workspace":r.get::<_,String>(0)?,"binding":r.get::<_,String>(1)?,"pin":r.get::<_,String>(2)?,"id":r.get::<_,i64>(3)?,"state":r.get::<_,String>(4)?,"attempt":r.get::<_,i64>(5)?,"revision":r.get::<_,i64>(6)?,"receipt":r.get::<_,bool>(7)?,"provider":r.get::<_,Option<String>>(8)?}))).map_err(|_| 503u16)?;
    rows.collect::<rusqlite::Result<Vec<_>>>()
        .map(Value::from)
        .map_err(|_| 503u16)
}
fn table_exists(db: &Connection, name: &str) -> rusqlite::Result<bool> {
    db.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name=?1)",
        [name],
        |r| r.get(0),
    )
}
fn collect<F>(db: &Connection, sql: &str, mut f: F) -> rusqlite::Result<Vec<Value>>
where
    F: FnMut(&rusqlite::Row<'_>) -> rusqlite::Result<Value>,
{
    let mut s = db.prepare(sql)?;
    let rows = s.query_map([], |r| f(r))?;
    rows.collect()
}
fn proc_metrics() -> (i64, i64) {
    let text = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    let get = |key: &str| {
        text.lines()
            .find_map(|l| {
                l.strip_prefix(key)
                    .and_then(|v| v.split_whitespace().next()?.parse().ok())
            })
            .unwrap_or(0)
    };
    (get("VmRSS:"), get("Threads:"))
}
