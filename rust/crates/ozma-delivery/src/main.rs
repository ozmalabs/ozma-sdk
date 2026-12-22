mod admin;
mod admin_view;
mod api;
mod assets;
mod dispatch;
mod dispatch_cli;
mod dispatch_remote;
mod dispatch_stop;
mod incidents;
mod install;
mod observations;
mod pack;
mod provider_authority;
mod provider_delta;
mod provider_image;
mod provider_metrics;
mod provider_move;
mod provider_plan;
mod provider_quorum;
mod provider_replica;
mod provider_select;
mod provider_server;
mod provider_store;
mod provider_sync;
mod provision;
mod quorum_transport;
mod remote_worker;
mod routes;
mod service_ledger;
mod state;
mod worker;
mod worker_cli;
mod worker_transport;
mod workspace_install;
mod workspace_measure;
mod workspace_intent;

use base64::{engine::general_purpose::STANDARD, Engine};
use bytes::Bytes;
use http_body_util::{BodyExt, Full, Limited};
use hyper::service::service_fn;
use hyper::{body::Incoming, header, Request, Response};
use hyper_util::rt::TokioIo;
use rusqlite::Connection;
use sha2::Digest;
use std::{path::PathBuf, sync::Arc, time::Duration};
use tokio::{net::TcpListener, sync::Semaphore, time::timeout};

type Resp = Response<Full<Bytes>>;
// Register before the cursor check so a commit cannot fall between check and wait.
// Only scope identities travel over this bounded, process-local channel.
static SAVES: std::sync::LazyLock<tokio::sync::broadcast::Sender<(String, String)>> =
    std::sync::LazyLock::new(|| tokio::sync::broadcast::channel(64).0);
static WATCHES: Semaphore = Semaphore::const_new(3);

// data_version is connection-local. Sample before the authorized cursor check
// and keep this same connection in autocommit mode until the next check.
fn data_version(db: &Connection) -> rusqlite::Result<i64> {
    db.query_row("PRAGMA data_version", [], |r| r.get(0))
}

async fn peer_commit(mut db: Connection, baseline: i64) {
    loop {
        tokio::time::sleep(Duration::from_millis(500)).await;
        match tokio::task::spawn_blocking(move || {
            let unchanged = data_version(&db).is_ok_and(|v| v == baseline);
            (db, unchanged)
        })
        .await
        {
            Ok((connection, true)) => db = connection,
            _ => return,
        }
    }
}
fn response(status: u16, mime: &'static str, body: Vec<u8>, extra: Vec<(String, String)>) -> Resp {
    let mut r=Response::builder().status(status).header(header::CONTENT_TYPE,mime)
      .header("Content-Security-Policy","default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
      .header("X-Content-Type-Options","nosniff").header("Cross-Origin-Resource-Policy","same-origin");
    if !extra
        .iter()
        .any(|(k, _)| k.eq_ignore_ascii_case("Cache-Control"))
    {
        r = r.header(header::CACHE_CONTROL, "private, no-store");
    }
    for (k, v) in extra {
        r = r.header(k, v);
    }
    r.body(Full::new(Bytes::from(body))).unwrap()
}
fn error(code: u16) -> Resp {
    response(
        code,
        "application/json",
        format!("{{\"error\":{code}}}").into_bytes(),
        if code == 401 {
            vec![("WWW-Authenticate".into(), "Basic realm=\"Ozma\"".into())]
        } else {
            vec![]
        },
    )
}
fn one(req: &Request<Incoming>, key: header::HeaderName) -> Option<String> {
    let mut vals = req.headers().get_all(key).iter();
    let a = vals.next()?.to_str().ok()?.to_owned();
    if vals.next().is_some() {
        return None;
    }
    Some(a)
}
async fn process(
    req: Request<Incoming>,
    root: PathBuf,
    port: u16,
    slots: Arc<Semaphore>,
    waiting: Arc<tokio::sync::Notify>,
) -> Resp {
    let method = req.method().as_str().to_owned();
    if !["GET", "POST", "PUT"].contains(&method.as_str()) {
        return error(405);
    }
    let host = match one(&req, header::HOST) {
        Some(h) if h == format!("localhost:{port}") || h == format!("127.0.0.1:{port}") => h,
        _ => return error(403),
    };
    let target = req.uri().to_string();
    let path = req.uri().path().to_owned();
    let range = one(&req, header::RANGE);
    let accept = one(&req, header::ACCEPT);
    if req.headers().contains_key(header::RANGE) && range.is_none() {
        return error(400);
    }
    if req.headers().contains_key(header::ORIGIN) && one(&req, header::ORIGIN).is_none() {
        return error(403);
    }
    if method == "GET"
        && (path.starts_with("/static/") || path == "/sw.js" || path == "/offline.html")
    {
        if let Some((mime, data)) = assets::get(&path) {
            return response(
                200,
                mime,
                data,
                vec![(
                    "Cache-Control".into(),
                    if path.starts_with("/static/") {
                        "public, max-age=31536000, immutable"
                    } else {
                        "no-store"
                    }
                    .into(),
                )],
            );
        }
        return error(404);
    }
    if method != "GET" {
        let origin = one(&req, header::ORIGIN);
        if origin
            .as_deref()
            .is_some_and(|o| o != format!("http://{host}"))
            || one(&req, header::HeaderName::from_static("x-ozma-action")).as_deref() != Some("1")
            || one(&req, header::CONTENT_TYPE).as_deref() != Some("application/json")
        {
            return error(403);
        }
    }
    let auth = match one(&req, header::AUTHORIZATION) {
        Some(a) => a,
        None => return error(401),
    };
    let (scheme, data) = match auth.split_once(' ') {
        Some(x) => x,
        None => return error(401),
    };
    let delegated = scheme == "Bearer";
    let publish = delegated && method == "POST" && target == "/observations";
    let worker = method == "POST"
        && matches!(
            target.as_str(),
            "/maintenance/claim" | "/maintenance/finish"
        );
    if worker {
        if !delegated {
            return error(403);
        }
        if req.headers().contains_key(header::TRANSFER_ENCODING)
            || one(&req, header::CONTENT_LENGTH).is_none()
        {
            return error(400);
        }
    }
    let (user, password) = if delegated {
        if !publish && !worker && (method != "GET" || path != "/plan") {
            return error(403);
        }
        (String::new(), data.to_owned())
    } else {
        if !scheme.eq_ignore_ascii_case("basic") {
            return error(401);
        }
        let decoded = match STANDARD.decode(data) {
            Ok(v) => v,
            Err(_) => return error(401),
        };
        let creds = match String::from_utf8(decoded) {
            Ok(v) => v,
            Err(_) => return error(401),
        };
        let (user, password) = match creds.split_once(':') {
            Some(x) => x,
            None => return error(401),
        };
        if user == "guest" {
            return error(401);
        }
        (user.to_owned(), password.to_owned())
    };
    let body = match Limited::new(
        req.into_body(),
        if publish || worker { 1024 } else { 2_101_248 },
    )
    .collect()
    .await
    {
        Ok(c) => c.to_bytes(),
        Err(_) => return error(413),
    };
    let shell = method == "GET"
        && (path == "/" || path == "/login")
        && !accept
            .as_ref()
            .is_some_and(|v| v.contains("application/json"));
    let mut receiver =
        if method == "GET" && path == "/plan" && target.split(['?', '&']).any(|s| s == "watch=1") {
            Some(SAVES.subscribe())
        } else {
            None
        };
    let mut watch = None;
    loop {
        let _slot = match timeout(Duration::from_secs(2), slots.clone().acquire_owned()).await {
            Ok(Ok(s)) => s,
            _ => return error(503),
        };
        let root2 = root.clone();
        let meth = method.clone();
        let target = target.clone();
        let range = range.clone();
        let body = body.clone();
        let actor = user.clone();
        let password = password.clone();
        let observe = receiver.is_some();
        let (reply, sources, wait_ms, monitor, watch_user) = match timeout(
            Duration::from_secs(4),
            tokio::task::spawn_blocking(move || {
                let user = actor;
                let _permit = _slot;
                let mut db = Connection::open_with_flags(
                    root2.join("host.sqlite"),
                    rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE,
                )
                .map_err(|_| 401u16)?;
                db.busy_timeout(Duration::from_secs(2))
                    .map_err(|_| 500u16)?;
                let computed = format!("{:x}", sha2::Sha256::digest(password.as_bytes()));
                if worker {
                    let reply = worker::delegated(&mut db, &computed, &target, &body)?;
                    return Ok((reply, vec![], 0, None, user));
                }
                if publish {
                    let reply = observations::publish(&mut db, &computed, &body)?;
                    return Ok((reply, vec![], 0, None, user));
                }
                let user = if delegated {
                    db.query_row(
                        "SELECT name FROM reading_tokens WHERE digest=? AND expires>unixepoch()",
                        [&computed],
                        |r| r.get::<_, String>(0),
                    )
                    .map_err(|_| 403u16)?
                } else {
                    let digest: String = db
                        .query_row("SELECT digest FROM users WHERE name=?1", [&user], |r| {
                            r.get(0)
                        })
                        .map_err(|_| 401u16)?;
                    use subtle::ConstantTimeEq;
                    if digest.as_bytes().ct_eq(computed.as_bytes()).unwrap_u8() != 1 {
                        return Err(401);
                    }
                    user
                };
                if shell {
                    return assets::get("/")
                        .map(|(m, b)| ((200, m, b, vec![]), vec![], 0, None, user))
                        .ok_or(500u16);
                }
                let mut observation = api::Observation {
                    range: range.as_deref(),
                    delegation: delegated.then_some(computed.as_str()),
                    ..Default::default()
                };
                let baseline = if observe {
                    Some(data_version(&db).map_err(|_| 503u16)?)
                } else {
                    None
                };
                let reply = api::dispatch(
                    &mut db,
                    &root2,
                    &user,
                    &meth,
                    &target,
                    &mut observation,
                    &body,
                )?;
                if meth == "PUT" && reply.0 == 200 {
                    if let Some(app) = target
                        .split('?')
                        .next()
                        .and_then(|p| p.strip_prefix("/state/"))
                    {
                        let _ = SAVES.send((user.clone(), app.to_owned()));
                    }
                }
                Ok((
                    reply,
                    observation.sources,
                    observation.wait_ms,
                    baseline.map(|v| (db, v)),
                    user,
                ))
            }),
        )
        .await
        {
            Ok(Ok(Ok(result))) => result,
            Ok(Ok(Err(c))) => return error(c),
            _ => return error(500),
        };
        let (s, m, b, mut h) = reply;
        if wait_ms > 0 && !sources.is_empty() {
            if s == 204 {
                if watch.is_none() {
                    let Ok(permit) = WATCHES.try_acquire() else {
                        return response(s, m, b, h);
                    };
                    watch = Some((
                        permit,
                        tokio::time::Instant::now() + Duration::from_millis(wait_ms),
                    ));
                    waiting.notify_one();
                }
                if let (Some(rx), Some((db, baseline)), Some((_, deadline))) =
                    (receiver.as_mut(), monitor, watch.as_ref())
                {
                    if tokio::time::Instant::now() < *deadline {
                        // An unrelated database commit may wake this loop, but
                        // only a changed scoped cursor can complete it early.
                        tokio::select! {
                            _ = tokio::time::sleep_until(*deadline) => (),
                            _ = peer_commit(db, baseline) => (),
                            _ = async {
                                while let Ok((actor, app)) = rx.recv().await {
                                    if actor == watch_user && sources.contains(&app) {
                                        break;
                                    }
                                }
                            } => (),
                        }
                        continue;
                    }
                }
            }
            if matches!(s, 200 | 204) {
                h.push(("X-Ozma-Watch".into(), "resume".into()));
            }
        }
        return response(s, m, b, h);
    }
}
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let command = match args.get(1).map(String::as_str) {
        Some("provider") if args.get(2).is_some_and(|s| s == "plan") => {
            Some(provider_plan::run(&args[3..]))
        }
        Some("provider")
            if args
                .get(2)
                .is_some_and(|s| matches!(s.as_str(), "guard" | "recover")) =>
        {
            Some(provider_authority::run(&args[2..]))
        }
        Some("provider") if args.get(2).is_some_and(|s| s == "sync") => {
            Some(provider_sync::run(&args[3..]))
        }
        Some("provision") if args.get(2).is_some_and(|s| s == "workspace") => {
            Some(workspace_install::run(&args[3..]))
        }
        Some("provider") if args.get(2).is_some_and(|s| s == "telemetry") => {
            Some(provider_metrics::run(&args[3..]))
        }
        Some("provider")
            if args
                .get(2)
                .is_some_and(|s| matches!(s.as_str(), "export" | "apply")) =>
        {
            Some(provider_image::run(&args[2..]))
        }
        Some("provider")
            if args
                .get(2)
                .is_some_and(|s| matches!(s.as_str(), "prepare" | "move")) =>
        {
            Some(provider_move::run(&args[2..]))
        }
        Some("provision")
            if args
                .get(2)
                .is_some_and(|a| matches!(a.as_str(), "admit" | "upgrade")) =>
        {
            Some(install::run(&args[2..]))
        }
        Some("provision") => Some(provision::run(&args[2..])),
        Some("provider") if args.get(2).is_some_and(|a| a == "replicate") => {
            Some(match &args[3..] {
                [src, dst] => provider_replica::replicate(
                    std::path::Path::new(src),
                    std::path::Path::new(dst),
                )
                .map(|v| println!("{v}")),
                _ => Err("expected replicate SOURCE DESTINATION".into()),
            })
        }
        Some("provider") if args.get(2).is_some_and(|a| a == "select") => {
            Some(provider_select::run(&args[3..]))
        }
        Some("provider") => Some(provider_server::run(&args[2..])),
        Some("dispatch") if args.get(2).is_some_and(|a| a == "stop-remote") => {
            Some(dispatch_stop::run(&args[3..]))
        }
        _ => None,
    };
    if let Some(result) = command {
        if let Err(e) = result {
            eprintln!("{e}");
            std::process::exit(2)
        }
        return;
    }
    if args.get(1).is_some_and(|v| v == "dispatch")
        && args
            .get(2)
            .is_some_and(|v| matches!(v.as_str(), "run" | "due"))
    {
        if let Err(message) = dispatch_cli::run(&args[2..]) {
            eprintln!("{message}");
            std::process::exit(2);
        }
        return;
    }
    if args.get(1).is_some_and(|s| s == "remote-maintenance")
        && args.get(2).is_none_or(|s| s.starts_with("--"))
    {
        match remote_worker::run(&args[2..]) {
            Ok(value) => println!("{value}"),
            Err(message) => {
                eprintln!("{message}");
                std::process::exit(2);
            }
        }
        return;
    }
    if args.get(1).is_some_and(|a| a == "maintenance")
        && args.get(2).is_none_or(|a| a.starts_with("--"))
    {
        if let Err(message) = worker_cli::run(&args[2..]) {
            eprintln!("{message}");
            std::process::exit(2);
        }
        return;
    }
    serve(args);
}

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn serve(args: Vec<String>) {
    if args.len() != 3 && !(args.len() == 5 && args[3] == "--workspace-routes") {
        eprintln!("usage: ozma-delivery ROOT PORT [--workspace-routes FILE]");
        std::process::exit(2)
    }
    let root = PathBuf::from(&args[1]);
    let port: u16 = match args[2].parse() {
        Ok(p) => p,
        Err(_) => {
            eprintln!("invalid port");
            std::process::exit(2)
        }
    };
    let db = match Connection::open_with_flags(
        root.join("host.sqlite"),
        rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE,
    ) {
        Ok(d) => d,
        Err(_) => {
            eprintln!("database unavailable");
            std::process::exit(1)
        }
    };
    let _ = db.busy_timeout(Duration::from_secs(2));
    if db
        .prepare("SELECT generation,edit,control FROM live_policy")
        .is_err()
        || db.prepare("SELECT control_epoch FROM ozmaqueue").is_err()
    {
        eprintln!("database not migrated");
        std::process::exit(1)
    }
    if let Some(path) = args.get(4) {
        if routes::load(std::path::Path::new(path), &root, &db).is_none() {
            eprintln!("invalid workspace routes");
            std::process::exit(2);
        }
    }
    drop(db);
    let listener = match TcpListener::bind(("127.0.0.1", port)).await {
        Ok(l) => l,
        Err(_) => {
            eprintln!("bind failed");
            std::process::exit(1)
        }
    };
    let actual = listener.local_addr().unwrap().port();
    println!("{{\"url\":\"http://127.0.0.1:{actual}\"}}");
    use std::io::Write;
    let _ = std::io::stdout().flush();
    let slots = Arc::new(Semaphore::new(4));
    let connections = Arc::new(Semaphore::new(8));
    loop {
        let permit = match connections.clone().acquire_owned().await {
            Ok(p) => p,
            Err(_) => continue,
        };
        let (stream, _) = match listener.accept().await {
            Ok(v) => v,
            Err(_) => {
                drop(permit);
                continue;
            }
        };
        let root = root.clone();
        let slots = slots.clone();
        tokio::spawn(async move {
            let _permit = permit;
            let waiting = Arc::new(tokio::sync::Notify::new());
            let watcher = waiting.clone();
            let service = service_fn(move |r| {
                let root = root.clone();
                let slots = slots.clone();
                let watcher = watcher.clone();
                async move {
                    Ok::<_, std::convert::Infallible>(
                        process(r, root, actual, slots, watcher).await,
                    )
                }
            });
            let mut builder = hyper::server::conn::http1::Builder::new();
            builder.max_buf_size(32768).keep_alive(false);
            let connection = builder.serve_connection(TokioIo::new(stream), service);
            tokio::pin!(connection);
            // Extend the normal deadline only after an authenticated watch is admitted.
            tokio::select! {
                _ = timeout(Duration::from_secs(5), &mut connection) => (),
                _ = waiting.notified() => {let _=timeout(Duration::from_secs(16), &mut connection).await;}
            }
        });
    }
}
