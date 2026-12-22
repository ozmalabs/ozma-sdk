//! Bounded pull of a single authorized package's decisions. Keep a separate
//! archive so a partial pull cannot be mistaken for a complete provider replica.
use crate::{dispatch_remote::Remote, provider_replica};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use std::path::Path;

pub fn run(args: &[String]) -> Result<(), String> {
    let [config, pin, cap, installation, path] = args else {
        return Err("sync CONFIG PIN CAPACITY INSTALLATION ARCHIVE".into());
    };
    let cap = cap.parse::<u64>().map_err(|_| "invalid capacity")?;
    if !(1..=1024).contains(&cap) {
        return Err("invalid capacity".into());
    }
    let remote = Remote::open(Path::new(config), "remote-ledger", pin, cap)?;
    if remote.installation != *installation {
        return Err("installation mismatch".into());
    }
    provider_replica::private(Path::new(path), true)?;
    let mut db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    let (added, total) = pull(&mut db, &remote, pin, cap).map_err(|e| e.to_string())?;
    println!(
        "{}",
        json!({"added":added,"total":total,"installation":installation})
    );
    Ok(())
}
fn pull(
    db: &mut Connection,
    remote: &Remote,
    pin: &str,
    cap: u64,
) -> Result<(u64, u64), Box<dyn std::error::Error>> {
    let setup = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if setup.query_row("SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT IN ('sync_scope','sync_decisions')",[],|r|r.get::<_,usize>(0))?>0{return Err("dedicated archive required".into())}
    setup.execute_batch("CREATE TABLE IF NOT EXISTS sync_scope(singleton INTEGER PRIMARY KEY CHECK(singleton=1),installation TEXT,pin TEXT,capacity INTEGER);CREATE TABLE IF NOT EXISTS sync_decisions(id TEXT PRIMARY KEY,descriptor TEXT,receipt TEXT);")?;
    setup.execute(
        "INSERT OR IGNORE INTO sync_scope VALUES(1,?,?,?)",
        (&remote.installation, pin, cap),
    )?;
    if !setup.query_row(
        "SELECT EXISTS(SELECT 1 FROM sync_scope WHERE installation=? AND pin=? AND capacity=?)",
        (&remote.installation, pin, cap),
        |r| r.get::<_, bool>(0),
    )? {
        return Err("scope mismatch".into());
    }
    setup.commit()?;
    // Recheck the last page so a concurrent append or a reordered migration cannot skip records.
    let count = db.query_row("SELECT count(*) FROM sync_decisions", [], |r| {
        r.get::<_, u64>(0)
    })?;
    let offset = count.saturating_sub(1);
    let page = remote.page(offset)?;
    if page["schema"] != "org.ozma.provider-page/1"
        || page["installation"] != remote.installation
        || page["pin"] != pin
        || page["offset"] != offset
    {
        return Err("wrong page".into());
    }
    let rows = page["records"]
        .as_array()
        .filter(|v| v.len() <= 4)
        .ok_or("invalid page")?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if tx.query_row("SELECT count(*) FROM sync_decisions", [], |r| {
        r.get::<_, u64>(0)
    })? != count
    {
        return Err("concurrent pull".into());
    }
    if count > 0 && rows.is_empty() {
        return Err("provider history shortened".into());
    }
    let mut added = 0;
    for (index, row) in rows.iter().enumerate() {
        let d = row[0].as_str().ok_or("invalid descriptor")?;
        let r = row[1].as_str().ok_or("invalid receipt")?;
        let desc: Value = serde_json::from_str(d)?;
        let id = desc["id"].as_str().ok_or("missing identity")?;
        provider_replica::validate(id, d, r)?;
        if desc["pin"] != pin {
            return Err("wrong package".into());
        }
        let old = tx
            .query_row(
                "SELECT descriptor,receipt FROM sync_decisions WHERE rowid=?",
                [offset + index as u64 + 1],
                |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)),
            )
            .optional()?;
        if let Some((a, b)) = old {
            if a != d || b != r {
                return Err("archive history changed; inspect and rescan separately".into());
            }
        } else {
            tx.execute("INSERT INTO sync_decisions VALUES(?,?,?)", (id, d, r))?;
            added += 1;
        }
    }
    if count + added > cap {
        return Err("capacity exceeded".into());
    }
    tx.commit()?;
    Ok((added, count + added))
}
