//! Local operator intent. No shell interpolation or arbitrary provider command.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::OpenOptions,
    io::Read,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
};
pub fn run(args: &[String]) -> Result<(), String> {
    let [file, rest @ ..] = args else {
        return Err("expected plan FILE [--approve SHA256]".into());
    };
    let f = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(file)
        .map_err(|_| "cannot open plan")?;
    let m = f.metadata().map_err(|_| "invalid plan")?;
    if !m.is_file()
        || m.nlink() != 1
        || m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o077 != 0
    {
        return Err("private operator plan required".into());
    }
    let mut bytes = Vec::new();
    f.take(8193)
        .read_to_end(&mut bytes)
        .map_err(|_| "plan read failed")?;
    if bytes.len() > 8192 {
        return Err("oversize plan".into());
    }
    let value: Value = serde_json::from_slice(&bytes).map_err(|_| "invalid plan JSON")?;
    let op = value["operation"].as_str().ok_or("missing operation")?;
    let fields: &[&str] = match op {
        "move" => &["source", "target", "replica", "installation", "nonce"],
        "guard" | "recover" => &["ledger", "authority", "installation", "epoch"],
        "replicate" => &["source", "replica"],
        "revoke" => &["ledger", "handle"],
        "sync" => &["binding", "pin", "capacity", "installation", "archive"],
        _ => return Err("unsupported plan operation".into()),
    };
    if value["schema"] != "org.ozma.provider-admin/1"
        || !value
            .as_object()
            .is_some_and(|v| v.len() == fields.len() + 2)
    {
        return Err("invalid plan fields".into());
    }
    let mut command = vec![op.to_owned()];
    for field in fields {
        let s = value[field]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or("missing string field")?;
        match *field {
            "installation" | "pin" | "nonce" | "handle"
                if s.len() == 64
                    && s.bytes()
                        .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) =>
            {
            }
            "epoch" | "capacity" if s.parse::<u64>().is_ok() => (),
            "source" | "target" | "replica" | "ledger" | "authority" | "archive" | "binding"
                if Path::new(s).is_absolute() =>
            {
            }
            _ => return Err(format!("invalid {field}")),
        }
        command.push(s.to_owned());
    }
    let digest = format!("{:x}", Sha256::digest(bytes));
    if rest.is_empty() {
        println!("{}", json!({"plan":value,"approval":digest}));
        return Ok(());
    }
    if !matches!(rest,[flag,sha] if flag=="--approve"&&sha==&digest) {
        return Err("approval mismatch".into());
    }
    match op {
        "move" => crate::provider_move::run(&command),
        "guard" | "recover" => crate::provider_authority::run(&command),
        "replicate" => {
            crate::provider_replica::replicate(Path::new(&command[1]), Path::new(&command[2]))
                .map(|v| println!("{v}"))
        }
        "revoke" => crate::provider_server::run(&command),
        "sync" => crate::provider_sync::run(&command[1..]),
        _ => Err("unsupported operation".into()),
    }
}
