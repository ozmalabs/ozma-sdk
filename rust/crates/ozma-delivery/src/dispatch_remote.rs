//! Restricted remote maintenance-provider bindings.
use crate::worker_transport::validate_origin;
use serde_json::{json, Value};
use std::{
    fs::OpenOptions,
    io::Read,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    time::Duration,
};

use sha2::{Digest, Sha256};
use std::{path::PathBuf, sync::Mutex, time::Instant};
struct Route {
    sites: Vec<PathBuf>,
    capacity: u64,
    sticky: bool,
    cooldown: u64,
    health: Mutex<Health>,
}
#[derive(Default)]
struct Health {
    active: usize,
    failures: [Option<Instant>; 8],
}
impl Route {
    fn candidates(&self, now: Instant) -> Result<Vec<usize>, String> {
        let health = self.health.lock().map_err(|_| "route unavailable")?;
        let first = if self.sticky { health.active } else { 0 };
        Ok((0..self.sites.len())
            .map(|offset| (first + offset) % self.sites.len())
            .filter(|i| {
                health.failures[*i]
                    .is_none_or(|at| now.saturating_duration_since(at).as_secs() >= self.cooldown)
            })
            .collect())
    }
}
pub struct Remote {
    provider: String,
    pin: String,
    pub remaining: Option<u64>,
    pub installation: String,
    origin: Option<String>,
    credential: Value,
    route: Option<Route>,
}

fn load(path: &Path) -> Result<Value, String> {
    let f = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "cannot open private provider file")?;
    let m = f.metadata().map_err(|_| "cannot inspect provider file")?;
    // SAFETY: geteuid has no preconditions.
    if !m.is_file()
        || m.nlink() != 1
        || m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o777 != 0o600
        || m.len() > 4096
    {
        return Err("expected owner-only 0600 provider file no larger than 4096 bytes".into());
    }
    let mut b = Vec::new();
    f.take(4097)
        .read_to_end(&mut b)
        .map_err(|_| "cannot read provider file")?;
    if b.len() > 4096 {
        return Err("provider file too large".into());
    }
    serde_json::from_slice(&b).map_err(|_| "invalid provider file".into())
}

fn request(
    ca: &Value,
    origin: &str,
    secret: &str,
    path: &str,
    body: &Value,
) -> Result<(u16, Option<Value>), String> {
    let raw = serde_json::to_vec(body).map_err(|_| "invalid request")?;
    let mut builder = ureq::Agent::config_builder();
    if let Some(pem) = ca.as_str() {
        use ureq::tls::{Certificate, RootCerts, TlsConfig};
        let cert = Certificate::from_pem(pem.as_bytes()).map_err(|_| "invalid CA")?;
        let roots = RootCerts::from([cert]);
        builder = builder.tls_config(TlsConfig::builder().root_certs(roots).build());
    }
    let a: ureq::Agent = builder
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(5)))
        .build()
        .into();
    let resp = match a
        .post(format!("{origin}{path}"))
        .header("X-Ozma-Action", "1")
        .header("Content-Type", "application/json")
        .header("Authorization", &format!("Bearer {secret}"))
        .send(&raw)
    {
        Ok(r) => r,
        Err(ureq::Error::StatusCode(c)) => return Ok((c, None)),
        Err(_) => return Err("remote provider request failed".into()),
    };
    let status = resp.status().as_u16();
    if status == 204 {
        return Ok((status, None));
    }
    if status != 200 {
        return Ok((status, None));
    }
    if resp
        .headers()
        .get("Content-Type")
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.split(';').next())
        != Some("application/json")
    {
        return Err("unexpected provider response type".into());
    }
    let mut bytes = Vec::new();
    resp.into_body()
        .into_reader()
        .take(4097)
        .read_to_end(&mut bytes)
        .map_err(|_| "provider response read failed")?;
    if bytes.len() > 4096 {
        return Err("provider response too large".into());
    }
    Ok((
        status,
        Some(serde_json::from_slice(&bytes).map_err(|_| "invalid provider JSON")?),
    ))
}

impl Remote {
    pub fn page(&self, offset: u64) -> Result<Value, String> {
        let (status, response) = request(
            &self.credential["caPem"],
            self.origin.as_deref().ok_or("ledger required")?,
            self.credential["secret"]
                .as_str()
                .ok_or("credential required")?,
            "/provider/evidence",
            &json!({"pin":self.pin,"installation":self.installation,"offset":offset}),
        )?;
        if status != 200 {
            return Err("provider sync denied".into());
        }
        response.ok_or_else(|| "missing evidence page".into())
    }
    pub fn is_loopback(&self) -> bool {
        self.origin
            .as_ref()
            .and_then(|s| s.parse::<ureq::http::Uri>().ok())
            .is_some_and(|u| u.host() == Some("127.0.0.1"))
    }
    pub fn open(config: &Path, provider: &str, pin: &str, capacity: u64) -> Result<Self, String> {
        if !matches!(provider, "remote-ledger" | "ozagia-console")
            || !valid_pin(pin)
            || capacity == 0
        {
            return Err("invalid provider, pin, or capacity".into());
        }
        let credential = load(config)?;
        if provider == "remote-ledger" && credential["schema"] == "org.ozma.provider-route/1" {
            if !credential.as_object().is_some_and(|m| {
                ["schema", "installation", "pin", "sites"]
                    .iter()
                    .all(|k| m.contains_key(*k))
                    && m.keys().all(|k| {
                        [
                            "schema",
                            "installation",
                            "pin",
                            "sites",
                            "policy",
                            "cooldown",
                        ]
                        .contains(&k.as_str())
                    })
            }) || credential["pin"] != pin
            {
                return Err("invalid route".into());
            }
            let installation = credential["installation"]
                .as_str()
                .filter(|s| valid_pin(s))
                .ok_or("invalid installation")?;
            let sites = credential["sites"]
                .as_array()
                .filter(|s| (1..=8).contains(&s.len()))
                .ok_or("invalid site count")?
                .iter()
                .map(|v| {
                    v.as_str()
                        .map(std::path::PathBuf::from)
                        .filter(|p| p.is_absolute())
                        .ok_or("absolute binding required")
                })
                .collect::<Result<Vec<_>, _>>()?;
            let policy = match credential.get("policy") {
                Some(v) => v.as_str().ok_or("invalid route policy")?,
                None => "preferred",
            };
            let cooldown_value = credential.get("cooldown");
            let cooldown = cooldown_value.and_then(Value::as_u64).unwrap_or(0);
            if !matches!(policy, "sticky" | "preferred")
                || cooldown > 300
                || cooldown_value.is_some_and(|v| !v.is_u64())
            {
                return Err("invalid route policy".into());
            }
            let route = Route {
                sites,
                capacity,
                sticky: policy == "sticky",
                cooldown,
                health: Mutex::default(),
            };
            let mut remote = Self::select(&route, installation, pin)?;
            remote.route = Some(route);
            return Ok(remote);
        }
        Self::single(credential, provider, pin, capacity)
    }
    fn select(route: &Route, installation: &str, pin: &str) -> Result<Self, String> {
        let capacity = route.capacity;
        for index in route.candidates(Instant::now())? {
            let site = &route.sites[index];
            match Self::single(load(site)?, "remote-ledger", pin, capacity) {
                Ok(remote) if remote.installation == installation => {
                    let mut health = route.health.lock().map_err(|_| "route unavailable")?;
                    health.active = index;
                    health.failures[index] = None;
                    return Ok(remote);
                }
                Ok(_) => return Err("provider installation changed".into()),
                Err(e)
                    if matches!(
                        e.as_str(),
                        "remote provider request failed" | "provider unavailable"
                    ) =>
                {
                    route
                        .health
                        .lock()
                        .map_err(|_| "route unavailable")?
                        .failures[index] = Some(Instant::now());
                    continue;
                }
                Err(e) => return Err(e),
            }
        }
        Err("no active provider".into())
    }
    fn single(credential: Value, provider: &str, pin: &str, capacity: u64) -> Result<Self, String> {
        let mut remaining = None;
        let mut installation = String::new();
        let origin = if provider == "remote-ledger" {
            if !(exact(&credential, &["origin", "secret", "pin"])
                || (exact(&credential, &["origin", "secret", "pin", "caPem"])
                    && credential["caPem"].is_string()
                    && credential["origin"]
                        .as_str()
                        .is_some_and(|s| s.starts_with("https://"))))
                || credential["pin"] != pin
            {
                return Err("invalid remote-ledger binding".into());
            }
            let o = credential["origin"].as_str().ok_or("invalid origin")?;
            validate_origin(o)?;
            let s = credential["secret"].as_str().ok_or("invalid secret")?;
            if s.len() != 43
                || !s
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
            {
                return Err("invalid secret".into());
            }
            let (status, c) = request(
                &credential["caPem"],
                o,
                s,
                "/provider/capabilities",
                &json!({}),
            )?;
            if matches!(status, 502..=504) {
                return Err("provider unavailable".into());
            }
            if status != 200
                || !c.as_ref().is_some_and(|v| {
                    v.as_object().is_some_and(|m| m.len() == 8)
                        && v["installation"].as_str().is_some_and(valid_pin)
                        && v["schema"] == "org.ozma.maintenance-provider/1"
                        && v["provider"] == provider
                        && v["operation"] == "record-service-request"
                        && v["evidence"] == "accepted"
                        && v["pin"] == pin
                        && v["capacity"] == capacity
                        && v["remaining"].as_u64().is_some()
                })
            {
                return Err("remote provider capability mismatch".into());
            }
            installation = c.as_ref().unwrap()["installation"]
                .as_str()
                .unwrap()
                .to_owned();
            remaining = c.and_then(|v| v["remaining"].as_u64());
            if remaining > Some(capacity) {
                return Err("invalid provider capacity".into());
            }
            Some(o.to_owned())
        } else {
            if !exact(&credential, &["port", "token", "execute", "pin"])
                || credential["pin"] != pin
                || credential["execute"] != true
                || !credential["port"]
                    .as_u64()
                    .is_some_and(|p| (1..=65535).contains(&p))
                || !credential["token"]
                    .as_str()
                    .is_some_and(|s| !s.is_empty() && s.len() <= 512)
            {
                return Err("invalid Ozagia binding".into());
            }
            if !credential["token"].as_str().is_some_and(|s| {
                s.len() <= 256
                    && s.bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"._~-".contains(&b))
            }) {
                return Err("invalid console token".into());
            }
            None
        };
        Ok(Self {
            provider: provider.into(),
            pin: pin.into(),
            remaining,
            installation,
            origin,
            credential,
            route: None,
        })
    }
    pub fn lookup(&self, descriptor: &Value) -> Result<Option<Value>, String> {
        self.call(descriptor, "lookup")
    }
    pub fn submit(&self, descriptor: &Value) -> Result<Value, String> {
        self.call(descriptor, "submit")?
            .ok_or_else(|| "missing provider receipt".into())
    }
    pub fn cancel(&self, d: &Value) -> Result<Value, String> {
        if self.provider != "remote-ledger" {
            return Err("unsupported cancellation".into());
        }
        self.call(d, "cancel")?
            .ok_or_else(|| "missing decision".into())
    }
    fn call(&self, d: &Value, action: &str) -> Result<Option<Value>, String> {
        if let Some(route) = &self.route {
            let active = Self::select(route, &self.installation, &self.pin)?;
            return match active.call(d, action) {
                Err(e)
                    if matches!(
                        e.as_str(),
                        "remote provider request failed"
                            | "remote provider status 502"
                            | "remote provider status 503"
                            | "remote provider status 504"
                    ) =>
                {
                    let replacement = Self::select(route, &self.installation, &self.pin)?;
                    let receipt = replacement.lookup(d)?;
                    if receipt.is_none() && action != "lookup" {
                        return Err("provider outcome uncertain".into());
                    }
                    Ok(receipt)
                }
                other => other,
            };
        }
        let submit = action == "submit";
        if !valid_descriptor(d, &self.provider, &self.pin) {
            return Err("invalid maintenance descriptor".into());
        }
        if self.provider == "remote-ledger" {
            let (status, v) = request(
                &self.credential["caPem"],
                self.origin.as_deref().unwrap(),
                self.credential["secret"].as_str().unwrap(),
                &format!("/provider/{action}"),
                d,
            )?;
            if status == 204 && !submit {
                return Ok(None);
            }
            if status == 507 && submit {
                return Err("full".into());
            }
            if status != 200 {
                return Err(format!("remote provider status {status}"));
            }
            let v = v.ok_or("missing provider receipt")?;
            let cancelled = v.as_object().is_some_and(|m| m.len() == 6)
                && v["id"] == d["id"]
                && v["provider"] == d["provider"]
                && v["schema"] == "org.ozma.maintenance-cancellation/1"
                && v["status"] == "cancelled"
                && v["cancelledAtMs"].as_i64().is_some_and(|t| t > 0);
            if !(valid_receipt(&v, d) || cancelled)
                || v["reference"] != format!("{:x}", Sha256::digest(d.to_string()))
            {
                return Err("invalid provider receipt".into());
            }
            return Ok(Some(v));
        }
        ozagia_call(&self.credential, d, submit, false)
    }
    pub fn recover(&self, d: &Value) -> Result<Option<Value>, String> {
        match self.lookup(d)? {
            None if self.provider == "ozagia-console" => {
                ozagia_call(&self.credential, d, false, true)
            }
            other => Ok(other),
        }
    }
}

fn exact(v: &Value, keys: &[&str]) -> bool {
    v.as_object()
        .is_some_and(|m| m.len() == keys.len() && keys.iter().all(|k| m.contains_key(*k)))
}
fn valid_pin(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
fn valid_descriptor(d: &Value, p: &str, pin: &str) -> bool {
    exact(
        d,
        &[
            "schema",
            "operation",
            "id",
            "pin",
            "job",
            "provider",
            "evidence",
        ],
    ) && d["schema"] == "org.ozma.maintenance-operation/1"
        && d["operation"] == "record-service-request"
        && d["provider"] == p
        && d["evidence"] == "accepted"
        && d["pin"] == pin
        && d["id"].as_str().is_some_and(valid_pin)
        && d["job"].as_u64().is_some_and(|n| n > 0)
}
fn valid_receipt(v: &Value, d: &Value) -> bool {
    exact(
        v,
        &[
            "schema",
            "id",
            "provider",
            "status",
            "reference",
            "acceptedAtMs",
        ],
    ) && v["schema"] == "org.ozma.maintenance-receipt/1"
        && v["id"] == d["id"]
        && v["provider"] == d["provider"]
        && v["status"] == "accepted"
        && v["reference"]
            .as_str()
            .is_some_and(|s| (1..=128).contains(&s.len()))
        && v["acceptedAtMs"].as_u64().is_some_and(|n| n > 0)
}

fn ozagia_call(b: &Value, d: &Value, submit: bool, recover: bool) -> Result<Option<Value>, String> {
    // Deliberately use only loopback and the same cookie/origin contract as the Python bridge.
    let port = b["port"].as_u64().unwrap();
    let token = b["token"].as_str().unwrap();
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(8)))
        .build()
        .into();
    let path = if recover {
        "/api/runs/lookup"
    } else if submit {
        "/api/runs/submit"
    } else {
        "/api/runs/requests"
    };
    let text=format!("Please review this service request and record it for human review. Do not perform, recommend, or initiate any repair. Maintenance job {}; operation {}.",d["job"],d["id"].as_str().unwrap());
    let body = json!({"request":text,"idempotency_key":d["id"]});
    let raw = serde_json::to_vec(&body).map_err(|_| "invalid request")?;
    let url = format!("http://127.0.0.1:{port}{path}");
    let sent = if submit || recover {
        agent
            .post(url)
            .header("Cookie", &format!("ozagia_console={token}"))
            .header("Origin", &format!("http://127.0.0.1:{port}"))
            .header("Content-Type", "application/json")
            .send(&raw)
    } else {
        agent
            .get(url)
            .header("Cookie", &format!("ozagia_console={token}"))
            .header("Origin", &format!("http://127.0.0.1:{port}"))
            .header("Content-Type", "application/json")
            .call()
    };
    let resp = match sent {
        Ok(r) => r,
        Err(_) => return Err("Ozagia request failed".into()),
    };
    if !matches!(resp.status().as_u16(), 200 | 201) {
        return Err("Ozagia request failed".into());
    }
    let mut bytes = Vec::new();
    resp.into_body()
        .into_reader()
        .take(1_048_577)
        .read_to_end(&mut bytes)
        .map_err(|_| "Ozagia response read failed")?;
    if bytes.len() > 1_048_576 {
        return Err("Ozagia response too large".into());
    }
    let v: Value = serde_json::from_slice(&bytes).map_err(|_| "invalid Ozagia JSON")?;
    if v.to_string().contains(token) {
        return Err("secret reflected by Ozagia".into());
    }
    let (reference, stamp) = if recover {
        if v["schema"] != "ozagia.console.run_lookup.v1" || v["accepted"] != true {
            return Ok(None);
        }
        (&v["session"], v["acceptedAtMs"].clone())
    } else if !submit {
        if v["schema"] != "ozagia.console.run_requests.v1"
            || v["truncated"] != false
            || !v["project"].is_object()
        {
            return Err("incomplete request list".into());
        }
        let mut found = None;
        for item in v["requests"].as_array().ok_or("missing requests")? {
            if !item["text"].is_string() || !item["requester"]["mine"].is_boolean() {
                return Err("invalid request".into());
            }
            if item["requester"]["mine"] == true
                && item["text"] == text
                && found.replace(item).is_some()
            {
                return Err("ambiguous request".into());
            }
        }
        let Some(item) = found else { return Ok(None) };
        (&item["id"], item["created_at"].clone())
    } else if v["schema"] == "ozagia.console.run_request_created.v1" && v["request"]["text"] == text
    {
        (&v["request"]["id"], v["request"]["created_at"].clone())
    } else if v["schema"] == "ozagia.console.run_submit.v1" && v["state"] == "running" {
        (
            &v["session"],
            json!(std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_err(|_| "clock error")?
                .as_millis()),
        )
    } else {
        return Err("unexpected console evidence".into());
    };
    let receipt = json!({"schema":"org.ozma.maintenance-receipt/1","id":d["id"],"provider":"ozagia-console","status":"accepted","reference":reference,"acceptedAtMs":stamp});
    if valid_receipt(&receipt, d) {
        Ok(Some(receipt))
    } else {
        Err("invalid Ozagia receipt".into())
    }
}

#[test]
fn ordered_route_cooldown() {
    let now = Instant::now();
    let mut route = Route {
        sites: vec!["a".into(), "b".into()],
        capacity: 1,
        sticky: true,
        cooldown: 2,
        health: Mutex::default(),
    };
    route.health.get_mut().unwrap().active = 1;
    assert_eq!(route.candidates(now).unwrap(), vec![1, 0]);
    route.sticky = false;
    assert_eq!(route.candidates(now).unwrap(), vec![0, 1]);
    route.health.get_mut().unwrap().failures[0] = Some(now);
    assert_eq!(route.candidates(now).unwrap(), vec![1]);
    assert_eq!(
        route
            .candidates(now + std::time::Duration::from_secs(2))
            .unwrap(),
        vec![0, 1]
    );
}
