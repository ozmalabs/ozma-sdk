//! Direct etcd gateway requests. Never retry an uncertain transaction.
use serde_json::Value;
use std::{io::Read, os::unix::fs::OpenOptionsExt, time::Duration};
use ureq::tls::{Certificate, ClientCert, PrivateKey, RootCerts, TlsConfig};

pub fn read(path: &str) -> Result<Vec<u8>, String> {
    let f = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "cannot open quorum input")?;
    if !f
        .metadata()
        .map_err(|_| "cannot stat quorum input")?
        .is_file()
    {
        return Err("regular file required".into());
    }
    let mut raw = Vec::new();
    f.take(65537)
        .read_to_end(&mut raw)
        .map_err(|_| "read failed")?;
    if raw.len() > 65536 {
        return Err("oversize quorum input".into());
    }
    Ok(raw)
}

pub fn post(config: &Value, path: &str, payload: &Value) -> Result<Value, String> {
    let urls = config["endpoints"].as_array().ok_or("missing gateways")?;
    let secure = urls[0].as_str().is_some_and(|s| s.starts_with("https://"));
    let mut endpoints = Vec::new();
    for url in urls {
        let endpoint = url.as_str().ok_or("invalid gateway")?;
        let uri = endpoint
            .parse::<ureq::http::Uri>()
            .map_err(|_| "invalid gateway")?;
        if endpoint.contains(['@', '#', '?'])
            || uri.path() != "/"
            || uri.host().is_none()
            || if secure {
                uri.scheme_str() != Some("https")
            } else {
                uri.scheme_str() != Some("http")
                    || uri.host() != Some("127.0.0.1")
                    || uri.port_u16().is_none()
            }
        {
            return Err("expected HTTPS or loopback gateways".into());
        }
        endpoints.push(endpoint.trim_end_matches('/'));
    }
    let mut builder = ureq::Agent::config_builder()
        .max_redirects(0)
        .proxy(None)
        .timeout_global(Some(Duration::from_secs(2)));
    if secure {
        let pem = |field: &str| read(config[field].as_str().ok_or("missing TLS file")?);
        let ca = Certificate::from_pem(&pem("ca")?).map_err(|_| "invalid CA")?;
        let cert =
            Certificate::from_pem(&pem("cert")?).map_err(|_| "invalid client certificate")?;
        let key = PrivateKey::from_pem(&pem("key")?).map_err(|_| "invalid client key")?;
        builder = builder.tls_config(
            TlsConfig::builder()
                .root_certs(RootCerts::from([ca]))
                .client_cert(Some(ClientCert::new_with_certs(&[cert], key)))
                .build(),
        );
    }
    let agent: ureq::Agent = builder.build().into();
    let bytes = serde_json::to_vec(payload).map_err(|_| "invalid transaction")?;
    for url in endpoints
        .into_iter()
        .take(if path == "/v3/kv/range" { 7 } else { 1 })
    {
        let Ok(mut response) = agent
            .post(format!("{url}{path}"))
            .header("Content-Type", "application/json")
            .send(bytes.as_slice())
        else {
            continue;
        };
        if response.status() != 200 {
            return Err("unexpected gateway response".into());
        }
        let body = response
            .body_mut()
            .with_config()
            .limit(65536)
            .read_to_vec()
            .map_err(|_| "invalid etcd response")?;
        let result: Value = serde_json::from_slice(&body).map_err(|_| "invalid etcd JSON")?;
        if !result.is_object() || result.get("error").is_some() {
            return Err("gateway failure".into());
        }
        return Ok(result);
    }
    Err("quorum gateway unavailable".into())
}
