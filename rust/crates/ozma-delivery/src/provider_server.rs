use crate::provider_store;
use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::body::Incoming;
use hyper::header::{AUTHORIZATION, CONTENT_LENGTH, CONTENT_TYPE, TRANSFER_ENCODING};
use hyper::server::conn::http1;
use hyper::service::service_fn;
use hyper::{Method, Request, Response};
use hyper_util::rt::TokioIo;
use serde_json::{json, Value};
use std::path::Path;
use std::sync::Arc;
use std::time::Duration;
use tokio::net::TcpListener;
use tokio::sync::Semaphore;

type Reply = Response<Full<Bytes>>;

fn response(status: u16, value: Option<Value>) -> Reply {
    let mut b = Response::builder().status(status);
    let body = match value {
        Some(v) => {
            b = b.header(CONTENT_TYPE, "application/json");
            serde_json::to_vec(&v).unwrap_or_default()
        }
        None => Vec::new(),
    };
    b.header(CONTENT_LENGTH, body.len())
        .body(Full::new(Bytes::from(body)))
        .unwrap()
}

fn token_ok(s: &str) -> bool {
    s.len() == 43
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
}

use crate::provider_quorum::Quorum;
async fn handle(path: &Path, quorum: Option<Arc<Quorum>>, req: Request<Incoming>) -> Reply {
    if req.method() != Method::POST {
        return response(405, None);
    }
    let headers = req.headers();
    for name in [
        CONTENT_LENGTH,
        AUTHORIZATION,
        CONTENT_TYPE,
        hyper::header::HeaderName::from_static("x-ozma-action"),
    ] {
        if headers.get_all(name).iter().count() != 1 {
            return response(400, None);
        }
    }
    if headers.contains_key(TRANSFER_ENCODING) {
        return response(400, None);
    }
    let Some(l) = headers.get(CONTENT_LENGTH).and_then(|v| v.to_str().ok()) else {
        return response(400, None);
    };
    if l.is_empty() || l.len() > 4 || !l.bytes().all(|c| c.is_ascii_digit()) {
        return response(400, None);
    }
    let Ok(len) = l.parse::<usize>() else {
        return response(400, None);
    };
    if len > 1024 {
        return response(413, None);
    }
    if headers.get("x-ozma-action").and_then(|v| v.to_str().ok()) != Some("1")
        || headers
            .get(CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .and_then(|s| s.split(';').next())
            != Some("application/json")
    {
        return response(400, None);
    }
    let Some(auth) = headers
        .get(AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
    else {
        return response(401, None);
    };
    if !token_ok(auth) {
        return response(401, None);
    }
    let route = req.uri().path().to_owned();
    if ![
        "/provider/capabilities",
        "/provider/lookup",
        "/provider/submit",
        "/provider/cancel",
        "/provider/evidence",
    ]
    .contains(&route.as_str())
    {
        return response(404, None);
    }
    let auth = auth.to_owned();
    let body = match req.into_body().collect().await {
        Ok(b) => b.to_bytes(),
        Err(_) => return response(400, None),
    };
    if body.len() != len {
        return response(400, None);
    }
    let value: Value = match serde_json::from_slice(&body) {
        Ok(v) => v,
        Err(_) => return response(400, None),
    };
    if route == "/provider/capabilities" && value != json!({}) {
        return response(400, None);
    }
    if let Some(q) = quorum {
        return match tokio::task::spawn_blocking(move || {
            provider_store::process(Path::new(&q.ledger), Some(&q), &auth, &route, &value)
        })
        .await
        {
            Ok(Ok((status, value))) => response(status, value),
            _ => response(503, None),
        };
    }
    match provider_store::process(path, None, &auth, &route, &value) {
        Ok((status, value)) => response(status, value),
        Err(_) => response(500, None),
    }
}

pub fn run(args: &[String]) -> Result<(), String> {
    let Some(command) = args.first().map(String::as_str) else {
        return Err("expected issue, revoke, or serve".into());
    };
    match command {
        "quorum" if args.len() == 3 && args[1] == "activate" => {
            let q = Quorum::load(&args[2])?;
            println!("{}", q.activate()?);
            Ok(())
        }
        "quorum" if args.len() == 5 && args[1] == "serve" && args[3] == "--port" => {
            let q = Quorum::load(&args[2])?;
            let port = args[4].parse().map_err(|_| "invalid port")?;
            q.remaining()?;
            provider_store::bind_site(&q).map_err(|e| e.to_string())?;
            serve(q.ledger.clone().into(), port, Some(Arc::new(q)))
        }
        "status" if args.len() == 2 => {
            println!("{}", provider_store::status(Path::new(&args[1]))?);
            Ok(())
        }
        "issue" | "issue-reader"
            if args.len() == 7 && args[3] == "--ttl" && args[5] == "--capacity" =>
        {
            let ttl = args[4].parse().map_err(|_| "invalid ttl")?;
            let capacity = args[6].parse().map_err(|_| "invalid capacity")?;
            let result = provider_store::issue(
                Path::new(&args[1]),
                &args[2],
                ttl,
                capacity,
                command == "issue-reader",
            )?;
            println!("{}", result);
            Ok(())
        }
        "revoke" if args.len() == 3 => {
            let revoked = provider_store::revoke(Path::new(&args[1]), &args[2])?;
            println!("{}", json!({"revoked": revoked}));
            Ok(())
        }
        "serve" if args.len() == 4 && args[2] == "--port" => {
            let port: u16 = args[3].parse().map_err(|_| "invalid port")?;
            let path = std::path::PathBuf::from(&args[1]);
            provider_store::open(&path)?;
            serve(path, port, None)
        }
        _ => Err(
            "expected issue, issue-reader, revoke, status, serve or quorum activate/serve".into(),
        ),
    }
}
fn serve(path: std::path::PathBuf, port: u16, quorum: Option<Arc<Quorum>>) -> Result<(), String> {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(4)
        .enable_all()
        .build()
        .map_err(|e| e.to_string())?;
    rt.block_on(async move {
        let listener = TcpListener::bind(("127.0.0.1", port))
            .await
            .map_err(|e| e.to_string())?;
        let actual = listener.local_addr().map_err(|e| e.to_string())?.port();
        println!(
            "{}",
            json!({"origin": format!("http://127.0.0.1:{actual}")})
        );
        use std::io::Write;
        std::io::stdout().flush().map_err(|e| e.to_string())?;
        let slots = Arc::new(Semaphore::new(32));
        loop {
            let (stream, peer) = listener.accept().await.map_err(|e| e.to_string())?;
            if !peer.ip().is_loopback() {
                continue;
            }
            let permit = match slots.clone().try_acquire_owned() {
                Ok(p) => p,
                Err(_) => continue,
            };
            let p = path.clone();
            let q = quorum.clone();
            tokio::spawn(async move {
                let _permit = permit;
                let io = TokioIo::new(stream);
                let svc = service_fn(move |req| {
                    let p = p.clone();
                    let q = q.clone();
                    async move { Ok::<_, std::convert::Infallible>(handle(&p, q, req).await) }
                });
                let _ = tokio::time::timeout(
                    Duration::from_secs(10),
                    http1::Builder::new()
                        .max_buf_size(8192)
                        .serve_connection(io, svc),
                )
                .await;
            });
        }
    })
}
