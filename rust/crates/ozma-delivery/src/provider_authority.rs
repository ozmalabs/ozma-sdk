//! Optional single-writer witness on a separate trusted local volume. The
//! rollback-journal transaction commits the decision on both devices.
use rusqlite::{Connection, TransactionBehavior::Immediate};
use serde_json::json;
use std::{
    fs,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn attach(db: &Connection, authority: &Path) -> Result<()> {
    crate::provider_replica::private(authority, false)?;
    db.execute(
        "ATTACH DATABASE ? AS witness",
        [authority.to_str().ok_or("invalid witness path")?],
    )?;
    for schema in ["main", "witness"] {
        let mode: String =
            db.query_row(&format!("PRAGMA {schema}.journal_mode"), [], |r| r.get(0))?;
        if mode != "delete" {
            return Err("rollback journal required".into());
        }
        db.execute_batch(&format!("PRAGMA {schema}.synchronous=FULL"))?;
    }
    Ok(())
}

pub fn connect(db: &Connection, path: &Path) -> Result<bool> {
    if !db.table_exists(None, "provider_owner")? {
        return Ok(false);
    }
    let witness: String = db.query_row("SELECT witness FROM provider_owner", [], |r| r.get(0))?;
    attach(db, Path::new(&witness))?;
    let m = fs::metadata(path)?;
    if !db.query_row("SELECT EXISTS(SELECT 1 FROM provider_owner o JOIN witness.ownership w USING(epoch,installation) WHERE w.device=? AND w.inode=?)",(m.dev(),m.ino()),|r|r.get::<_,bool>(0))?{return Err("stale owner".into())}
    Ok(true)
}

pub fn check(db: &Connection, attached: bool) -> Result<()> {
    if attached {
        if !db.query_row("SELECT EXISTS(SELECT 1 FROM provider_owner JOIN witness.ownership USING(epoch,installation))",[],|r|r.get::<_,bool>(0))?{return Err("retired owner".into())}
    } else if db.table_exists(None, "provider_owner")? {
        return Err("retry with witness".into());
    }
    Ok(())
}

pub fn run(args: &[String]) -> std::result::Result<(), String> {
    change(args).map_err(|e| e.to_string())
}
fn change(args: &[String]) -> Result<()> {
    let [op, provider, witness, installation, epoch] = args else {
        return Err("expected guard|recover LEDGER AUTHORITY INSTALLATION EXPECTED_EPOCH".into());
    };
    let epoch = epoch.parse::<i64>()?;
    let guard = op == "guard";
    if (guard && epoch != 0) || (!guard && epoch < 1) || epoch == i64::MAX {
        return Err("invalid epoch".into());
    }
    let provider = Path::new(provider);
    let witness = Path::new(witness);
    crate::provider_replica::private(if guard { provider } else { witness }, false)?;
    let new = if guard { witness } else { provider };
    fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(new)?
        .sync_all()?;
    let mut db = crate::provider_store::open(provider)?;
    let witness = witness.canonicalize()?;
    attach(&db, &witness)?;
    let tx = db.transaction_with_behavior(Immediate)?;
    if tx.table_exists(None, "provider_handoff")? {
        return Err("cannot combine transfer and witness modes".into());
    }
    if guard {
        if crate::provider_store::installation(&tx)? != *installation {
            return Err("installation mismatch".into());
        }
        tx.execute_batch("CREATE TABLE witness.ownership(installation TEXT PRIMARY KEY, epoch INTEGER, device INTEGER, inode INTEGER, capacity INTEGER);CREATE TABLE witness.decisions(id TEXT PRIMARY KEY,descriptor TEXT,receipt TEXT);INSERT INTO witness.decisions SELECT * FROM main.maintenance_requests ORDER BY rowid;")?;
        let cap: String = tx.query_row(
            "SELECT value FROM maintenance_metadata WHERE key='remote_capacity'",
            [],
            |r| r.get(0),
        )?;
        tx.execute(
            "INSERT INTO witness.ownership VALUES(?,0,0,0,?)",
            (installation, cap.parse::<u64>()?),
        )?;
    } else {
        let cap: u64 = tx.query_row(
            "SELECT capacity FROM witness.ownership WHERE installation=? AND epoch=?",
            (installation, epoch),
            |r| r.get(0),
        )?;
        tx.execute(
            "INSERT INTO maintenance_metadata VALUES('installation',?),('remote_capacity',?)",
            (installation, cap.to_string()),
        )?;
        tx.execute_batch(
            "INSERT INTO maintenance_requests SELECT * FROM witness.decisions ORDER BY rowid",
        )?;
    }
    let count: u64 = tx.query_row("SELECT count(*) FROM witness.decisions", [], |r| r.get(0))?;
    let cap: u64 = tx.query_row("SELECT capacity FROM witness.ownership", [], |r| r.get(0))?;
    if !(1..=1024).contains(&cap) || count > cap {
        return Err("invalid witness capacity".into());
    }
    {
        let mut stmt = tx.prepare("SELECT id,descriptor,receipt FROM witness.decisions")?;
        let mut rows = stmt.query([])?;
        while let Some(row) = rows.next()? {
            crate::provider_replica::validate(
                &row.get::<_, String>(0)?,
                &row.get::<_, String>(1)?,
                &row.get::<_, String>(2)?,
            )?;
        }
    }
    let m = fs::metadata(provider)?;
    if tx.execute("UPDATE witness.ownership SET epoch=epoch+1,device=?,inode=? WHERE installation=? AND epoch=?",(m.dev(),m.ino(),installation,epoch))?!=1{return Err("stale recovery".into())}
    tx.execute_batch("CREATE TABLE provider_owner(installation TEXT,epoch INTEGER,witness TEXT);CREATE TRIGGER require_witness BEFORE INSERT ON maintenance_requests BEGIN SELECT RAISE(ABORT,'witness required');END;")?;
    tx.execute(
        "INSERT INTO provider_owner VALUES(?,?,?)",
        (
            installation,
            epoch + 1,
            witness.to_str().ok_or("invalid witness path")?,
        ),
    )?;
    tx.commit()?;
    println!(
        "{}",
        json!({"installation":installation,"epoch":epoch+1,"decisions":count})
    );
    Ok(())
}
