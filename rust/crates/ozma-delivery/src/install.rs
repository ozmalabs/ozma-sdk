//! Operator-only installation for self-contained, non-privileged manifests.
use rusqlite::{Connection, OpenFlags, TransactionBehavior};
use serde_json::json;
use std::{
    fs::{File, OpenOptions},
    io::Read,
    os::unix::fs::OpenOptionsExt,
    path::Path,
};

pub fn run(args: &[String]) -> Result<(), String> {
    let [command, root, source, pin, id, rest @ ..] = args else {
        return Err(
            "expected admit ROOT IMAGE PIN APP or upgrade ROOT IMAGE PIN APP PREVIOUS_PIN".into(),
        );
    };
    if (command == "admit" && !rest.is_empty())
        || (command == "upgrade" && rest.len() != 1)
        || !(1..=96).contains(&id.len())
        || !id.as_bytes()[0].is_ascii_alphanumeric()
        || !id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        || pin.len() != 64
        || !pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    {
        return Err("invalid admission".into());
    }
    let root = Path::new(root);
    let mut db =
        Connection::open_with_flags(root.join("host.sqlite"), OpenFlags::SQLITE_OPEN_READ_WRITE)
            .map_err(|_| "missing host")?;
    let mut input = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(source)
        .map_err(|_| "cannot open package")?;
    if !input.metadata().map_err(|_| "package metadata")?.is_file() {
        return Err("regular package required".into());
    }
    let stage = root.join(format!(".admit-{}", std::process::id()));
    let mut output = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&stage)
        .map_err(|_| "cannot stage package")?;
    let result = (|| -> Result<(), String> {
        const LIMIT: u64 = 64 * 1024 * 1024;
        if std::io::copy(&mut input.by_ref().take(LIMIT + 1), &mut output)
            .map_err(|_| "package copy failed")?
            > LIMIT
        {
            return Err("oversized package".into());
        }
        output.sync_all().map_err(|_| "sync failed")?;
        let key = format!("app:{id}");
        let (app, revision, _) = crate::pack::inspect_file(&stage, pin, &key)
            .map_err(|_| "package verification failed")?;
        let kind = app["kind"].as_str().ok_or("missing kind")?;
        let title = app["title"].as_str().ok_or("missing title")?;
        if !matches!(
            kind,
            "calculator" | "notes" | "markdown" | "contacts" | "calendar"
        ) || app["id"] != *id
            || !(1..=128).contains(&title.chars().count())
            || !app.as_object().is_some_and(|o| {
                o.keys().all(|k| {
                    matches!(
                        k.as_str(),
                        "kind" | "title" | "id" | "application" | "intent"
                    )
                })
            })
        {
            return Err("unsupported application profile".into());
        }
        if kind == "calculator" {
            if app.as_object().unwrap().len() != 3 {
                return Err("unexpected calculator extension".into());
            }
        } else {
            verify(&app, id, kind, title)?;
        }
        let tx = db
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(|_| "busy host")?;
        if command=="admit"{
            tx.execute("INSERT INTO apps(id,title,kind,pin,resource) VALUES(?,?,?,?,?)",[id,title,kind,pin,&key]).map_err(|_|"application already installed")?;
        }else if tx.execute("UPDATE apps SET title=?,pin=? WHERE id=? AND pin=? AND kind=? AND resource=? AND NOT EXISTS(SELECT 1 FROM grants WHERE app=? AND capability IS NOT NULL)",[title,pin,id,&rest[0],kind,&key,id]).map_err(|_|"upgrade denied")?!=1{return Err("stale or privileged application".into())}
        let dest = root.join(format!("{pin}.ozro"));
        if dest.exists() {
            if dest.is_symlink()
                || crate::pack::inspect_file(&dest, pin, &key)
                    .map_err(|_| "invalid stored package")?
                    .1
                    != revision
            {
                return Err("package conflict".into());
            }
        } else {
            std::fs::hard_link(&stage, dest).map_err(|_| "package install failed")?;
            File::open(root)
                .and_then(|f| f.sync_all())
                .map_err(|_| "directory sync failed")?;
        }
        tx.commit().map_err(|_| "admission failed")?;
        println!(
            "{}",
            json!({"id":id,"pin":pin,"revision":revision,"kind":kind})
        );
        Ok(())
    })();
    let _ = std::fs::remove_file(stage);
    result
}

fn verify(app: &serde_json::Value, id: &str, kind: &str, title: &str) -> Result<(), String> {
    use sha2::{Digest, Sha256};
    let role = match kind {
        "notes" => "plain-text",
        "markdown" => "markdown-text",
        "contacts" => "address-book",
        "calendar" => "dated-events",
        _ => return Err("unsupported role".into()),
    };
    let mut expected: serde_json::Value =
        serde_json::from_str(if matches!(kind, "notes" | "markdown") {
            include_str!("text-profile.json")
        } else {
            include_str!("records-profile.json")
        })
        .map_err(|_| "invalid bundled profile")?;
    let manifest = json!({"id":id,"title":title,"kind":kind});
    let save = &expected["intent"]["extensions"]["org.ozma.document-save/1"];
    let base = if save.is_null() {
        manifest
    } else {
        json!({"manifest":manifest,"save":save})
    };
    let mut encoded = String::new();
    for c in base.to_string().chars() {
        if c < '\u{7f}' {
            encoded.push(c)
        } else {
            for n in c.encode_utf16(&mut [0; 2]) {
                encoded.push_str(&format!("\\u{n:04x}"))
            }
        }
    }
    let revision = json!(format!("{:x}", Sha256::digest(encoded)));
    let a = &mut expected["application"];
    a["app_id"] = json!(id);
    a["revision"] = revision.clone();
    for task in ["inspect", "save"] {
        a["tasks"][task]["permissions"] = json!([kind]);
    }
    let i = &mut expected["intent"];
    i["application"] = json!({"id":id,"revision":revision});
    i["revision"] = revision;
    i["content"][0]["entity"]["id"] = json!(id);
    i["content"][0]["role"] = json!(role);
    if app["application"] != expected["application"] || app["intent"] != expected["intent"] {
        return Err("unsupported or inconsistent application intent".into());
    }
    Ok(())
}
