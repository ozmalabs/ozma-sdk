use std::{io::Read, time::Duration};

/// Validate the configured transport origin before using it for worker requests.
pub fn validate_origin(origin: &str) -> Result<(), String> {
    let uri: ureq::http::Uri = origin.parse().map_err(|_| "invalid origin".to_owned())?;
    let scheme = uri
        .scheme_str()
        .ok_or_else(|| "invalid origin".to_owned())?;
    let authority = uri.authority().ok_or_else(|| "invalid origin".to_owned())?;
    if origin != format!("{scheme}://{authority}")
        || authority.as_str().contains('@')
        || uri.path_and_query().is_some_and(|pq| pq.as_str() != "/")
    {
        return Err("origin must not contain credentials, path, or query".to_owned());
    }
    match scheme {
        "https" if !authority.as_str().is_empty() => Ok(()),
        "http" => {
            let host = uri.host().unwrap_or("");
            let port = uri.port_u16();
            if host == "127.0.0.1" && port.is_some() {
                Ok(())
            } else {
                Err("HTTP origin must be literal 127.0.0.1 with an explicit port".to_owned())
            }
        }
        _ => Err("origin must use HTTPS (or loopback HTTP)".to_owned()),
    }
}

/// Post one worker command to its configured origin.
pub fn post(
    origin: &str,
    secret: &str,
    command: &str,
    body: &serde_json::Value,
) -> Result<Option<serde_json::Value>, String> {
    if !matches!(command, "claim" | "finish") {
        return Err("invalid worker command".to_owned());
    }
    validate_origin(origin)?;
    let raw = serde_json::to_vec(body).map_err(|_| "invalid request body".to_owned())?;
    if raw.len() > 1024 {
        return Err("request body exceeds 1024 bytes".to_owned());
    }
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(5)))
        .build()
        .into();
    let url = format!("{}/maintenance/{command}", origin.trim_end_matches('/'));
    let response = match agent
        .post(url)
        .header("X-Ozma-Action", "1")
        .header("Content-Type", "application/json")
        .header("Authorization", &format!("Bearer {secret}"))
        .send(&raw)
    {
        Ok(r) => r,
        Err(ureq::Error::StatusCode(code)) => {
            return Err(format!("worker request failed with status {code}"));
        }
        Err(_) => return Err("worker request failed".to_owned()),
    };
    let status = response.status();
    if status == 204 && command == "claim" {
        return Ok(None);
    }
    if status != 200 {
        return Err(format!("worker request failed with status {status}"));
    }
    if response
        .headers()
        .get("Content-Type")
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.split(';').next())
        != Some("application/json")
    {
        return Err("unexpected response type".into());
    }
    let mut limited = response.into_body().into_reader().take(4097);
    let mut bytes = Vec::new();
    limited
        .read_to_end(&mut bytes)
        .map_err(|_| "failed reading worker response".to_owned())?;
    if bytes.len() > 4096 {
        return Err("worker response exceeds 4096 bytes".to_owned());
    }
    serde_json::from_slice(&bytes)
        .map(Some)
        .map_err(|_| "invalid worker response JSON".to_owned())
}
