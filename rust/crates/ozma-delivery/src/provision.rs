use rusqlite::{params, Connection, OptionalExtension};
use std::path::Path;

fn fail<T>(message: &str) -> Result<T, String> {
    Err(message.into())
}
fn valid_pin(pin: &str) -> bool {
    pin.len() == 64
        && pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

pub fn run(args: &[String]) -> Result<(), String> {
    match args.first().map(String::as_str) {
        Some("inspect") if args.len() == 3 => fail("inspect requires an app id; use inspect ROOT PIN APP"),
        Some("inspect") if args.len() == 4 => {
            let (manifest, _, _) = crate::pack::manifest(Path::new(&args[1]), &args[2], &format!("app:{}", args[3]))
                .map_err(|_| "image unavailable or invalid".to_string())?;
            println!("{}", serde_json::to_string(&manifest).map_err(|_| "invalid manifest")?);
            Ok(())
        }
        Some(op @ ("grant" | "revoke")) if args.len() == 5 => {
            let root = Path::new(&args[1]); let app = &args[2]; let pin = &args[3]; let principal = &args[4];
            if !valid_pin(pin) || principal.is_empty() || principal == "guest" { return fail("invalid request"); }
            let mut db = Connection::open_with_flags(root.join("host.sqlite"),rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE).map_err(|_| "host unavailable".to_string())?;
            let tx = db.transaction().map_err(|_| "host unavailable".to_string())?;
            let row: Option<(String,String)> = tx.query_row("SELECT kind,pin FROM apps WHERE id=?", [app], |r| Ok((r.get(0)?,r.get(1)?))).optional().map_err(|_| "host unavailable".to_string())?;
            let (kind,current) = row.ok_or_else(|| "app unavailable".to_string())?;
            if current != *pin { return fail("pin mismatch"); }
            if !matches!(kind.as_str(), "calculator"|"notes"|"markdown"|"calendar"|"contacts") { return fail("privileged app refused"); }
            let user: bool = tx.query_row("SELECT EXISTS(SELECT 1 FROM users WHERE name=?)", [principal], |r| r.get(0)).map_err(|_| "host unavailable".to_string())?;
            if !user { return fail("unknown principal"); }
            if op == "grant" {
                let n = tx.execute("INSERT INTO grants(name,app,capability) VALUES(?,?,NULL) ON CONFLICT(name,app) DO NOTHING", params![principal,app]).map_err(|_| "grant refused".to_string())?;
                if n == 0 { return fail("grant already exists"); }
            } else {
                let cap: Option<String> = tx.query_row("SELECT capability FROM grants WHERE name=? AND app=?", params![principal,app], |r| r.get(0)).optional().map_err(|_| "host unavailable".to_string())?.flatten();
                if cap.is_some() { return fail("privileged grant refused"); }
                if tx.execute("DELETE FROM grants WHERE name=? AND app=? AND capability IS NULL", params![principal,app]).map_err(|_| "revoke refused".to_string())? != 1 { return fail("view-only grant unavailable"); }
            }
            tx.commit().map_err(|_| "host unavailable".to_string())?; Ok(())
        }
        _ => fail("usage: ozma-delivery provision inspect ROOT PIN APP | grant ROOT APP PIN PRINCIPAL | revoke ROOT APP PIN PRINCIPAL"),
    }
}
