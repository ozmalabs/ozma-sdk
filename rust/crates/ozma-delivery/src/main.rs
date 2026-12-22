mod admin;
mod admin_view;
mod api;
mod assets;
mod pack;
mod state;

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
async fn process(req: Request<Incoming>, root: PathBuf, port: u16, slots: Arc<Semaphore>) -> Resp {
    let _slot = match timeout(Duration::from_secs(5), slots.clone().acquire_owned()).await {
        Ok(Ok(s)) => s,
        _ => return error(503),
    };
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
    let body = match Limited::new(req.into_body(), 2_101_248).collect().await {
        Ok(c) => c.to_bytes(),
        Err(_) => return error(413),
    };
    let root2 = root.clone();
    let user = user.to_owned();
    let password = password.to_owned();
    let meth = method.clone();
    let target = target.clone();
    let shell = method == "GET"
        && (path == "/" || path == "/login")
        && !accept
            .as_ref()
            .is_some_and(|v| v.contains("application/json"));
    match timeout(
        Duration::from_secs(4),
        tokio::task::spawn_blocking(move || {
            let _permit = _slot;
            let mut db = Connection::open_with_flags(
                root2.join("host.sqlite"),
                rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE,
            )
            .map_err(|_| 401u16)?;
            db.busy_timeout(Duration::from_secs(2))
                .map_err(|_| 500u16)?;
            let digest: String = db
                .query_row("SELECT digest FROM users WHERE name=?1", [&user], |r| {
                    r.get(0)
                })
                .map_err(|_| 401u16)?;
            let computed = format!("{:x}", sha2::Sha256::digest(password.as_bytes()));
            use subtle::ConstantTimeEq;
            if digest.as_bytes().ct_eq(computed.as_bytes()).unwrap_u8() != 1 {
                return Err(401);
            }
            if shell {
                return assets::get("/")
                    .map(|(m, b)| (200, m, b, vec![]))
                    .ok_or(500u16);
            }
            api::dispatch(
                &mut db,
                &root2,
                &user,
                &meth,
                &target,
                range.as_deref(),
                &body,
            )
        }),
    )
    .await
    {
        Ok(Ok(Ok((s, m, b, h)))) => response(s, m, b, h),
        Ok(Ok(Err(c))) => error(c),
        _ => error(500),
    }
}
#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: ozma-delivery ROOT PORT");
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
            let service = service_fn(move |r| {
                let root = root.clone();
                let slots = slots.clone();
                async move { Ok::<_, std::convert::Infallible>(process(r, root, actual, slots).await) }
            });
            let mut builder = hyper::server::conn::http1::Builder::new();
            builder.max_buf_size(32768).keep_alive(false);
            let _ = timeout(
                Duration::from_secs(5),
                builder.serve_connection(TokioIo::new(stream), service),
            )
            .await;
        });
    }
}
