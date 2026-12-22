//! One private durable slot per remote worker. Persist intent before sending:
//! an ambiguous claim must never silently reserve a second job.
use crate::worker_transport::{post, validate_origin};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::fd::AsRawFd,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

fn private(path: &Path, dir: bool) -> Result<File, String> {
    let f = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "cannot open private worker file or directory")?;
    let m = f.metadata().map_err(|_| "cannot inspect worker file")?;
    // SAFETY: geteuid takes no pointers and has no preconditions.
    if m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o077 != 0
        || if dir {
            !m.is_dir()
        } else {
            !m.is_file() || m.nlink() != 1
        }
    {
        return Err("expected private owner-only file or directory".into());
    }
    Ok(f)
}

fn read(path: &Path, max: u64) -> Result<String, String> {
    let mut s = String::new();
    private(path, false)?
        .take(max + 1)
        .read_to_string(&mut s)
        .map_err(|_| "invalid worker file")?;
    if s.len() as u64 > max {
        return Err("worker file too large".into());
    }
    Ok(s)
}

fn save(dir: &File, path: &Path, state: &Value) -> Result<(), String> {
    let tmp = path.with_extension("tmp");
    if tmp
        .try_exists()
        .map_err(|_| "cannot inspect worker journal")?
    {
        private(&tmp, false)?;
        fs::remove_file(&tmp).map_err(|_| "cannot replace stale journal")?;
    }
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&tmp)
        .map_err(|_| "cannot create worker journal")?;
    file.write_all(state.to_string().as_bytes())
        .and_then(|_| file.sync_all())
        .and_then(|_| fs::rename(tmp, path))
        .and_then(|_| dir.sync_all())
        .map_err(|_| "cannot persist worker journal".into())
}

fn valid_secret(s: &str) -> bool {
    s.len() == 43
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

fn public(state: &Value) -> Value {
    let mut out = json!({"state":state["phase"]});
    for field in [
        "id",
        "pin",
        "worker",
        "deadline",
        "attempt",
        "finished",
        "available",
        "outcome",
    ] {
        if let Some(v) = state.get(field) {
            out[field] = v.clone()
        }
    }
    if state["phase"] == "claimed" && state["deadline"].as_u64().unwrap_or_default() <= now() {
        out["state"] = json!("expired");
    }
    out
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

pub fn run(args: &[String]) -> Result<Value, String> {
    if !matches!(args.len(), 11 | 12) {
        return Err("remote-maintenance --origin URL --credential FILE --state DIR --worker ID --pin PIN claim|recover|status|finish OUTCOME".into());
    }
    let opts: HashMap<_, _> = args[..10]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|a| (a[0].as_str(), a[1].as_str()))
        .collect();
    let get = |k: &str| opts.get(k).copied().ok_or("missing worker option");
    let origin = get("--origin")?;
    validate_origin(origin)?;
    let worker = get("--worker")?;
    let pin = get("--pin")?;
    if pin.len() != 64
        || !pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        || worker.len() > 48
        || !worker.starts_with(|c: char| c.is_ascii_lowercase())
        || !worker
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
    {
        return Err("invalid worker or pin".into());
    }
    let command = args[10].as_str();
    let outcome = args.get(11).map(String::as_str);
    if !matches!(
        (command, outcome),
        ("claim" | "recover" | "status", None) | ("finish", Some("retry" | "failed" | "completed"))
    ) {
        return Err("invalid command or outcome".into());
    }
    let credential = read(Path::new(get("--credential")?), 128)?;
    let secret = credential.trim_end();
    if !valid_secret(secret) {
        return Err("invalid worker credential".into());
    }
    let root = Path::new(get("--state")?);
    let dir = private(root, true)?;
    let credential_path =
        fs::canonicalize(get("--credential")?).map_err(|_| "invalid credential path")?;
    if credential_path.starts_with(fs::canonicalize(root).map_err(|_| "invalid state path")?) {
        return Err("keep the credential outside the dedicated state directory".into());
    }
    // SAFETY: dir owns this descriptor through the last journal write. Closing
    // it releases the advisory lock, including on error or process exit.
    if unsafe { libc::flock(dir.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err("worker state busy".into());
    }
    let path = root.join("worker.json");
    let scope = json!({"schema":"org.ozma.remote-worker/1","origin":origin,"worker":worker,"pin":pin,"credential":format!("{:x}",Sha256::digest(secret.as_bytes()))});
    let mut state = match fs::symlink_metadata(&path) {
        Ok(_) => {
            let old: Value =
                serde_json::from_str(&read(&path, 4096)?).map_err(|_| "invalid worker journal")?;
            if !scope.as_object().unwrap().iter().all(|(k, v)| old[k] == *v) {
                return Err("worker journal scope mismatch".into());
            }
            old
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => scope.clone(),
        Err(_) => return Err("cannot inspect worker journal".into()),
    };
    let phase = state["phase"].as_str().unwrap_or("idle");
    if command == "status" {
        return Ok(if phase == "idle" {
            Value::Null
        } else {
            public(&state)
        });
    }
    if matches!(command, "claim" | "recover") {
        const MAX_SEQUENCE: u64 = (1 << 53) - 1;
        if command == "claim" {
            match phase {
                "claimed" => return Ok(public(&state)),
                "idle" | "completed" | "failed" | "pending" => (),
                _ => return Err("unconfirmed operation; reconcile before claiming".into()),
            }
            let last = state
                .get("sequence")
                .map_or(Some(0), Value::as_u64)
                .filter(|v| *v < MAX_SEQUENCE)
                .ok_or("invalid sequence")?;
            let mut bytes = [0u8; 32];
            getrandom::getrandom(&mut bytes).map_err(|_| "random source unavailable")?;
            state = scope.clone();
            state["phase"] = json!("claiming");
            state["sequence"] = json!(last + 1);
            state["token"] = json!(URL_SAFE_NO_PAD.encode(bytes));
            save(&dir, &path, &state)?;
        } else if phase != "claiming"
            || !state["sequence"]
                .as_u64()
                .is_some_and(|n| (1..=MAX_SEQUENCE).contains(&n))
            || !state["token"].as_str().is_some_and(valid_secret)
        {
            return Err("no recoverable claim; inspect owner before continuing".into());
        }
        let request = json!({"sequence":state["sequence"],"token":state["token"]});
        let Some(lease) = post(origin, secret, "claim", &request)? else {
            state = scope;
            state["sequence"] = request["sequence"].clone();
            save(&dir, &path, &state)?;
            return Ok(Value::Null);
        };
        if lease.as_object().map(|o| o.len()) != Some(6)
            || lease["pin"] != pin
            || lease["worker"] != worker
            || !lease["id"]
                .as_u64()
                .is_some_and(|i| i > 0 && i <= i64::MAX as u64)
            || !lease["attempt"]
                .as_u64()
                .is_some_and(|a| (1..=10).contains(&a))
            || lease["token"] != request["token"]
            || lease["deadline"].as_u64().unwrap_or_default() <= now()
        {
            return Err("unexpected lease; reconcile with owner".into());
        }
        state["phase"] = json!("claimed");
        for k in ["id", "attempt", "deadline", "token"] {
            state[k] = lease[k].clone()
        }
    } else {
        if matches!(phase, "completed" | "failed" | "pending") && state["outcome"] == json!(outcome)
        {
            return Ok(public(&state));
        }
        if !(phase == "claimed" || phase == "finishing" && state["outcome"] == json!(outcome)) {
            return Err("no matching lease or outcome".into());
        }
        if phase == "claimed" && public(&state)["state"] == "expired" {
            return Err("expired lease; reconcile with owner".into());
        }
        state["phase"] = json!("finishing");
        state["outcome"] = json!(outcome);
        save(&dir, &path, &state)?;
        let receipt = post(
            origin,
            secret,
            "finish",
            &json!({"pin":pin,"id":state["id"],"token":state["token"],"outcome":outcome}),
        )?
        .ok_or("missing receipt")?;
        if receipt.as_object().map(|o| o.len()) != Some(8)
            || receipt.get("deadline") != Some(&Value::Null)
            || receipt.get("finished").is_none()
            || receipt["worker"] != worker
            || receipt["pin"] != pin
            || receipt["id"] != state["id"]
            || receipt["attempt"] != state["attempt"]
            || !matches!(
                (outcome, receipt["state"].as_str()),
                (Some("retry"), Some("pending" | "failed"))
                    | (Some("completed"), Some("completed"))
                    | (Some("failed"), Some("failed"))
            )
            || !receipt["available"].is_u64()
            || (if receipt["state"] == "pending" {
                !receipt["finished"].is_null()
            } else {
                !receipt["finished"].is_u64()
            })
        {
            return Err("unexpected receipt; reconcile with owner".into());
        }
        state.as_object_mut().unwrap().remove("token");
        state["phase"] = receipt["state"].clone();
        for k in ["deadline", "finished", "available"] {
            state[k] = receipt[k].clone()
        }
    }
    save(&dir, &path, &state)?;
    Ok(public(&state))
}
