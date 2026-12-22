//! Publish provider-ledger telemetry using host-issued observation tokens.
use rusqlite::Connection;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs,
    os::unix::fs::MetadataExt,
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

fn private_json(path: &Path) -> Result<Value, String> {
    use std::os::unix::fs::OpenOptionsExt;
    let file = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|e| e.to_string())?;
    let m = file.metadata().map_err(|e| e.to_string())?;
    if !m.is_file()
        || m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o077 != 0
        || m.nlink() != 1
        || m.len() > 4096
    {
        return Err("private publication-token file required".into());
    }
    serde_json::from_reader(file).map_err(|e| e.to_string())
}

fn metrics(path: &Path) -> Result<BTreeMap<String, u64>, String> {
    crate::provider_replica::private(path, false)?;
    if !path.is_file() {
        return Err("missing ledger".into());
    }
    let db = Connection::open_with_flags(
        path,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    db.execute_batch("BEGIN").map_err(|e| e.to_string())?;
    let tables = {
        let mut s = db
            .prepare("SELECT name FROM sqlite_master WHERE type='table'")
            .map_err(|e| e.to_string())?;
        let tables = s
            .query_map([], |r| r.get::<_, String>(0))
            .map_err(|e| e.to_string())?
            .collect::<Result<std::collections::HashSet<_>, _>>()
            .map_err(|e| e.to_string())?;
        tables
    };
    if !tables.contains("provider_credentials") {
        return Err("not a provider ledger".into());
    }
    let capacity: String = db
        .query_row(
            "SELECT value FROM maintenance_metadata WHERE key='remote_capacity'",
            [],
            |r| r.get(0),
        )
        .map_err(|_| "provider ledger has no fixed capacity")?;
    let capacity = capacity
        .parse::<u64>()
        .map_err(|_| "invalid provider capacity")?;
    let used: u64 = db
        .query_row("SELECT count(*) FROM maintenance_requests", [], |r| {
            r.get(0)
        })
        .map_err(|e| e.to_string())?;
    let cancellations:u64=db.query_row("SELECT count(*) FROM maintenance_requests WHERE json_extract(receipt,'$.status')='cancelled'",[],|r|r.get(0)).map_err(|e|e.to_string())?;
    let credentials: u64 = db
        .query_row(
            "SELECT count(*) FROM provider_credentials WHERE expires>unixepoch()",
            [],
            |r| r.get(0),
        )
        .map_err(|e| e.to_string())?;
    let retired = if tables.contains("provider_handoff") {
        db.query_row(
            "SELECT EXISTS(SELECT 1 FROM provider_handoff WHERE direction='retired')",
            [],
            |r| r.get::<_, bool>(0),
        )
        .map_err(|e| e.to_string())? as u64
    } else {
        0
    };
    let mut result = BTreeMap::new();
    result.insert("used-slots".into(), used);
    result.insert("remaining-slots".into(), capacity.saturating_sub(used));
    result.insert(
        "database-bytes".into(),
        fs::metadata(path).map_err(|e| e.to_string())?.len(),
    );
    result.insert("active-credentials".into(), credentials);
    result.insert("cancellations".into(), cancellations);
    result.insert("retired".into(), retired);
    Ok(result)
}

#[cfg(target_os = "linux")]
fn process_metrics(pid: u32) -> Result<BTreeMap<String, u64>, String> {
    let proc = Path::new("/proc").join(pid.to_string());
    let meta = fs::metadata(&proc).map_err(|e| e.to_string())?;
    if meta.uid() != unsafe { libc::geteuid() } {
        return Err("process is not owned by operator".into());
    }
    let exe = fs::canonicalize(proc.join("exe")).map_err(|e| e.to_string())?;
    if exe
        != fs::canonicalize(std::env::current_exe().map_err(|e| e.to_string())?)
            .map_err(|e| e.to_string())?
    {
        return Err("process executable does not match current binary".into());
    }
    let stat = fs::read_to_string(proc.join("stat")).map_err(|e| e.to_string())?;
    let tail = stat.rsplit_once(") ").ok_or("invalid process stat")?.1;
    let fields: Vec<_> = tail.split_whitespace().collect();
    let ticks: u64 = fields
        .get(11)
        .ok_or("invalid process stat")?
        .parse()
        .map_err(|_| "invalid process cpu")?;
    let ticks = ticks.saturating_add(
        fields
            .get(12)
            .ok_or("invalid system ticks")?
            .parse()
            .map_err(|_| "invalid system ticks")?,
    );
    let rss: i64 = fields
        .get(21)
        .ok_or("invalid process stat")?
        .parse()
        .map_err(|_| "invalid process rss")?;
    let hz = unsafe { libc::sysconf(libc::_SC_CLK_TCK) };
    let page = unsafe { libc::sysconf(libc::_SC_PAGESIZE) };
    if hz <= 0 || page <= 0 {
        return Err("cannot read process metrics".into());
    }
    let io = fs::read_to_string(proc.join("io")).map_err(|e| e.to_string())?;
    let writes = io
        .lines()
        .find_map(|l| {
            l.strip_prefix("write_bytes:")
                .and_then(|v| v.trim().parse::<u64>().ok())
        })
        .ok_or("invalid process io")?;
    Ok(BTreeMap::from([
        (
            "rss-kib".into(),
            (rss.max(0) as u64).saturating_mul(page as u64) / 1024,
        ),
        ("cpu-ms".into(), ticks.saturating_mul(1000) / (hz as u64)),
        ("write-bytes".into(), writes),
    ]))
}
#[cfg(not(target_os = "linux"))]
fn process_metrics(_: u32) -> Result<BTreeMap<String, u64>, String> {
    Err("--pid is supported only on Linux".into())
}

pub fn run(args: &[String]) -> Result<(), String> {
    if args.len() < 4 {
        return Err("usage: provider telemetry LEDGER ROOT --tokens FILE [--pid PID]".into());
    }
    let (ledger, root) = (Path::new(&args[0]), Path::new(&args[1]));
    let mut token_file = None;
    let mut pid = None;
    let mut i = 2;
    while i < args.len() {
        match args[i].as_str() {
            "--tokens" => {
                i += 1;
                token_file = Some(Path::new(args.get(i).ok_or("missing token file")?).to_owned());
            }
            "--pid" => {
                i += 1;
                pid = Some(
                    args.get(i)
                        .ok_or("missing pid")?
                        .parse::<u32>()
                        .map_err(|_| "invalid pid")?,
                );
            }
            _ => return Err("unknown telemetry option".into()),
        }
        i += 1;
    }
    let grants = private_json(&token_file.ok_or("missing --tokens")?)?;
    let grants = grants
        .as_array()
        .ok_or("token file must contain a grant list")?;
    if !(1..=9).contains(&grants.len()) {
        return Err("token file must contain a non-empty grant list".into());
    }
    let mut values = metrics(ledger)?;
    if let Some(pid) = pid {
        values.extend(process_metrics(pid)?);
    }
    let mut db = Connection::open_with_flags(
        root.join("host.sqlite"),
        rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE | rusqlite::OpenFlags::SQLITE_OPEN_NOFOLLOW,
    )
    .map_err(|e| e.to_string())?;
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as u64;
    let mut seen = std::collections::HashSet::new();
    let mut parsed = Vec::new();
    for grant in grants {
        if grant
            .as_object()
            .is_none_or(|o| o.len() != 2 || !o.contains_key("metric") || !o.contains_key("token"))
        {
            return Err("invalid publication grant".into());
        }
        let metric = grant["metric"].as_str().ok_or("invalid metric")?;
        let token = grant["token"].as_str().ok_or("invalid token")?;
        if !values.contains_key(metric) || !seen.insert(metric.to_owned()) {
            return Err("unknown or duplicate metric".into());
        }
        let digest = format!("{:x}", Sha256::digest(token.as_bytes()));
        let allowed:bool=db.query_row("SELECT EXISTS(SELECT 1 FROM observations WHERE workspace='provider-telemetry' AND binding=? AND digest=? AND expires>unixepoch())",(metric,digest),|r|r.get(0)).map_err(|e|e.to_string())?;
        if !allowed {
            return Err("publication token is not granted for metric".into());
        }
        parsed.push((metric.to_owned(), token.to_owned()));
    }
    for (metric, token) in parsed {
        let sample = json!({"publisher":"local-provider-ledger","observedAtMs":stamp,"quality":"good","value":values[&metric].to_string()});
        let body = serde_json::to_vec(&sample).map_err(|e| e.to_string())?;
        let digest = format!("{:x}", Sha256::digest(token.as_bytes()));
        crate::observations::publish(&mut db, &digest, &body)
            .map_err(|c| format!("observation publication failed: {c}"))?;
    }
    println!("{}", json!({"published":seen.len()}));
    Ok(())
}
