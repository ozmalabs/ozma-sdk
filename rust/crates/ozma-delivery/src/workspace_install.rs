//! Constrained native workspace admission entry point.
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::Value;
use std::path::Path;

const PROFILES: &str = include_str!("workspace-profiles.json");

/// Validate `ROOT IMAGE PIN APP PRINCIPAL` and reject unless the entire package
/// (including its generated canonical profile) is supported.
pub fn run(args: &[String]) -> Result<(), String> {
    let [root, image, pin, app, principal] = args else {
        return Err("expected ROOT IMAGE PIN APP PRINCIPAL".into());
    };
    if pin.len() != 64
        || !pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        || app.is_empty()
        || app.len() > 96
        || principal.is_empty()
        || principal == "guest"
    {
        return Err("invalid workspace admission".into());
    }
    let profiles: Value = serde_json::from_str(PROFILES).map_err(|_| "invalid bundled profiles")?;
    let canonical = profiles.get(app).ok_or("unsupported workspace profile")?;
    use std::{
        fs::{File, OpenOptions},
        io::Read,
        os::unix::fs::OpenOptionsExt,
    };
    let dir = Path::new(root);
    let src = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(image)
        .map_err(|_| "invalid source")?;
    if !src.metadata().map_err(|_| "invalid file")?.is_file() {
        return Err("regular file required".into());
    }
    let stage = dir.join(format!(".workspace-{}", std::process::id()));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&stage)
        .map_err(|_| "cannot stage image")?;
    let result = (|| -> Result<(), String> {
        const LIMIT: u64 = 64 * 1024 * 1024;
        if std::io::copy(&mut src.take(LIMIT + 1), &mut file).map_err(|_| "copy failed")? > LIMIT {
            return Err("image too large".into());
        }
        file.sync_all().map_err(|_| "sync failed")?;
        let dest = dir.join(format!("{pin}.ozro"));
        if dest.is_symlink() {
            return Err("unsafe destination".into());
        }
        let resources = canonical["resources"]
            .as_object()
            .ok_or("invalid profile")?;
        let mut entries = Vec::new();
        for (key, digest) in resources {
            let (manifest, _, _) = crate::pack::inspect_checked(&stage, pin, key, digest.as_str())
                .map_err(|_| "unsupported workspace resource")?;
            if dest.exists() {
                crate::pack::inspect_checked(&dest, pin, key, digest.as_str())
                    .map_err(|_| "stored resource mismatch")?;
            }
            entries.push((key, manifest));
        }
        let mut db = Connection::open_with_flags(
            Path::new(root).join("host.sqlite"),
            OpenFlags::SQLITE_OPEN_READ_WRITE,
        )
        .map_err(|_| "missing initialized host")?;
        let tx = db
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(|_| "busy host")?;
        let existing: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM users WHERE name=?1 AND name!='guest')",
                [principal],
                |r| r.get(0),
            )
            .optional()
            .map_err(|_| "host schema unavailable")?
            .unwrap_or(false);
        if !existing {
            return Err("existing non-guest principal required".into());
        }
        for sql in canonical["ddl"].as_array().ok_or("profile schema")? {
            tx.execute_batch(sql.as_str().ok_or("invalid schema")?)
                .map_err(|e| e.to_string())?;
        }
        for (key, manifest) in entries {
            let id = manifest["id"].as_str().ok_or("missing id")?;
            let kind = manifest["kind"].as_str().ok_or("missing kind")?;
            tx.execute(
                "INSERT INTO apps VALUES(?,?,?,?,?)",
                [
                    id,
                    manifest["title"].as_str().ok_or("missing title")?,
                    kind,
                    pin,
                    key,
                ],
            )
            .map_err(|e| e.to_string())?;
            tx.execute(
                "INSERT INTO grants VALUES(?,?,?)",
                [principal.as_str(), id, kind],
            )
            .map_err(|e| e.to_string())?;
        }
        for row in canonical["policy"].as_array().ok_or("invalid policy")? {
            tx.execute(
                "INSERT INTO incident_policy VALUES(?,?,?,?,?,?,?,?)",
                rusqlite::params![
                    app,
                    pin,
                    row[2].as_str(),
                    row[3].as_str(),
                    row[4].as_str(),
                    row[5].as_str(),
                    row[6].as_str(),
                    row[7].as_i64()
                ],
            )
            .map_err(|e| e.to_string())?;
        }
        if !dest.exists() {
            std::fs::hard_link(&stage, &dest).map_err(|_| "install failed")?;
            File::open(dir)
                .and_then(|f| f.sync_all())
                .map_err(|_| "sync failed")?;
        }
        tx.commit().map_err(|_| "workspace commit failed")?;
        println!(
            "{}",
            serde_json::json!({"id":app,"pin":pin,"resources":resources.len()})
        );
        Ok(())
    })();
    let _ = std::fs::remove_file(stage);
    result
}
