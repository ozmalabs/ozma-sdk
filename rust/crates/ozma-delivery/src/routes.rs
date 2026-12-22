//! Operator-only remote routes. No URL or secret is accepted from a package.
use rusqlite::Connection;
use serde_json::{json, Value};
use std::{
    fs,
    io::Read,
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    sync::{Mutex, OnceLock},
    time::Duration,
};

static ROUTES: OnceLock<Vec<Route>> = OnceLock::new();
static SLOTS: tokio::sync::Semaphore = tokio::sync::Semaphore::const_new(2);

pub struct Route {
    config: Value,
    auth: String,
    agent: ureq::Agent,
    offer: Value,
    target: String,
    revision: String,
    last: Mutex<Option<Value>>,
}

pub fn find(user: &str, app: &str, surface: &str, binding: &str) -> Option<&'static Route> {
    ROUTES.get()?.iter().find(|r| {
        r.config["principal"] == user
            && r.config["workspace"] == app
            && r.config["surface"] == surface
            && r.binding() == binding
    })
}

pub fn load(path: &Path, root: &Path, db: &Connection) -> Option<()> {
    let data: Value = serde_json::from_slice(&fs::read(path).ok()?).ok()?;
    if data["schema"] != "org.ozma.workspace-routes/1" || data.as_object()?.len() != 2 {
        return None;
    }
    let configs = data["routes"].as_array()?;
    if !(1..=64).contains(&configs.len()) {
        return None;
    }
    let mut routes: Vec<Route> = Vec::new();
    for c in configs {
        let user = c["principal"].as_str()?;
        let app = c["workspace"].as_str()?;
        let id = c["surface"].as_str()?;
        let key = c["binding"].as_str()?;
        let pin = c["pin"].as_str()?;
        let origin = c["origin"].as_str()?;
        let uri = origin.parse::<hyper::Uri>().ok()?;
        if c.as_object()?.len() != 8 + usize::from(c.get("provider").is_some())
            || !(1..=65536).contains(&c["maxBytes"].as_u64()?)
            || uri.authority()?.as_str().contains('@')
            || origin
                != format!(
                    "{}://{}{}",
                    uri.scheme_str()?,
                    uri.authority()?,
                    if origin.ends_with('/') { "/" } else { "" }
                )
            || !(uri.scheme_str()? == "https"
                || (uri.scheme_str()? == "http" && matches!(uri.host()?, "127.0.0.1" | "[::1]")))
            || routes
                .iter()
                .filter(|r| {
                    r.config["principal"] == user
                        && r.config["workspace"] == app
                        && r.config["surface"] == id
                })
                .count()
                >= 2
            || routes.iter().any(|r| {
                r.config["principal"] == user
                    && r.config["workspace"] == app
                    && r.config["surface"] == id
                    && r.binding() == key
            })
        {
            return None;
        }
        let secret = fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(path.parent()?.join(c["tokenFile"].as_str()?))
            .ok()?;
        let meta = secret.metadata().ok()?;
        if !meta.is_file() || meta.mode() & 0o077 != 0 || meta.len() > 128 {
            return None;
        }
        let mut text = String::new();
        secret.take(128).read_to_string(&mut text).ok()?;
        let token = text.trim();
        if token.len() != 43
            || !token
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
        {
            return None;
        }
        let tx = db.unchecked_transaction().ok()?;
        if ozma_authority::granted_pin(&tx, user, app, "workspace").ok()?? != pin {
            return None;
        }
        let (parent, _, _) = crate::pack::manifest(root, pin, &format!("app:{app}")).ok()?;
        let comp = &parent["composition"];
        if comp["bindings"]
            .as_array()?
            .iter()
            .any(|v| v.get("incident").is_some() && (v["id"] == key || v["input"] == key))
        {
            return None;
        }
        let b = comp["bindings"].as_array()?.iter().find(|b| {
            b["id"] == key
                && b["targets"]
                    .as_array()
                    .is_some_and(|ts| ts.iter().any(|t| t == id))
        })?;
        let member =
            |s: &str| comp["members"].as_array()?.iter().find(|m| m["id"] == s)?["target"].as_str();
        let target = member(id)?;
        for child in [target, member(b["source"].as_str()?)?] {
            if ozma_authority::granted_pin(&tx, user, child, "document").ok()?? != pin {
                return None;
            }
        }
        let provider = c.get("provider").unwrap_or(c);
        let remote_pin = provider["pin"].as_str()?;
        let remote_app = provider["workspace"].as_str()?;
        let remote_surface = provider["surface"].as_str()?;
        let remote_id = provider["binding"].as_str()?;
        let (target, offer) = if c.get("provider").is_some() {
            if provider.as_object()?.len() != 4
                || [remote_app, remote_surface, remote_id]
                    .iter()
                    .any(|s| !crate::api::ident(s))
            {
                return None;
            }
            let (owner, _, _) =
                crate::pack::manifest(root, remote_pin, &format!("app:{remote_app}")).ok()?;
            let remote = &owner["composition"];
            if owner["kind"] != "workspace"
                || owner["id"] != remote_app
                || !matches!(b["type"].as_str(), Some("integer" | "money" | "quantity"))
                || [comp, remote].iter().any(|c| {
                    c["dataContract"] != crate::api::DATA.0["schema"]
                        || c["dataRevision"] != crate::api::DATA.1.as_str()
                })
            {
                return None;
            }
            let binding = remote["bindings"].as_array()?.iter().find(|v| {
                v["id"] == remote_id
                    && v["targets"]
                        .as_array()
                        .is_some_and(|ts| ts.iter().any(|t| t == remote_surface))
            })?;
            if binding["access"] != "read"
                || binding["type"] != b["type"]
                || binding["measure"] != b["measure"]
            {
                return None;
            }
            let src = b["source"].as_str()?;
            let other = binding["source"].as_str()?;
            if !crate::api::ident(other) {
                return None;
            }
            let (local, _, _) =
                crate::pack::manifest(root, pin, &format!("surface:{app}:{src}")).ok()?;
            let (external, _, _) =
                crate::pack::manifest(root, remote_pin, &format!("surface:{remote_app}:{other}"))
                    .ok()?;
            if local["surface"] != external["surface"] {
                return None;
            }
            let member = remote["members"]
                .as_array()?
                .iter()
                .find(|m| m["id"] == remote_surface)?;
            (
                member["target"].as_str()?.to_owned(),
                json!({"id":remote_id,"source":other,"type":b["type"],"measure":b["measure"]}),
            )
        } else {
            (
                target.to_owned(),
                json!({"id":key,"source":b["source"],"type":b["type"],"measure":b["measure"]}),
            )
        };
        let (child, revision, _) = crate::pack::manifest(
            root,
            remote_pin,
            &format!("surface:{remote_app}:{remote_surface}"),
        )
        .ok()?;
        if child["id"] != target {
            return None;
        }
        let agent = ureq::Agent::config_builder()
            .proxy(None)
            .max_redirects(0)
            .timeout_global(Some(Duration::from_millis(1500)))
            .build()
            .into();
        routes.push(Route {
            config: c.clone(),
            agent,
            auth: format!("Bearer {token}"),
            target,
            revision,
            offer,
            last: Mutex::new(None),
        });
    }
    ROUTES.set(routes).ok()
}

pub fn fetch(routes: &[&Route], pin: &str) -> Option<Value> {
    let [first, rest @ ..] = routes else {
        return None;
    };
    if rest.len() > 1 {
        return None;
    }
    let mut results = json!({});
    std::thread::scope(|scope| {
        let other = rest
            .first()
            .map(|r| std::thread::Builder::new().spawn_scoped(scope, move || r.fetch(pin)));
        results[first.binding().as_str()?] = first.fetch(pin);
        if let Some(task) = other {
            results[rest[0].binding().as_str()?] = task
                .ok()
                .and_then(|t| t.join().ok())
                .unwrap_or_else(|| json!({"value":null,"version":0}));
        }
        Some(results)
    })
}

impl Route {
    pub fn binding(&self) -> &Value {
        &self.config["binding"]
    }
    fn provider(&self) -> &Value {
        self.config.get("provider").unwrap_or(&self.config)
    }
    fn get(&self, view: &str, since: &str) -> Option<Value> {
        let c = &self.config;
        let url = format!(
            "{}/plan?app={}&surface={}&binding={}&view={view}&since={since}",
            c["origin"].as_str()?.trim_end_matches('/'),
            self.provider()["workspace"].as_str()?,
            self.provider()["surface"].as_str()?,
            self.provider()["binding"].as_str()?
        );
        let mut response = self
            .agent
            .get(url)
            .header("Authorization", &self.auth)
            .header("Accept", "application/json")
            .call()
            .ok()?;
        if response.status() == 204 && since != "initial" {
            return Some(Value::Null);
        }
        if response.status() != 200
            || response
                .headers()
                .get("content-type")?
                .to_str()
                .ok()?
                .split(';')
                .next()?
                != "application/json"
        {
            return None;
        }
        let raw = response
            .body_mut()
            .with_config()
            .limit(c["maxBytes"].as_u64()?)
            .read_to_vec()
            .ok()?;
        let v: Value = serde_json::from_slice(&raw).ok()?;
        (v.is_object()
            && v["principal"] == c["principal"]
            && v["pin"] == self.provider()["pin"]
            && v["app"] == self.target
            && v["revision"] == self.revision)
            .then_some(v)
    }
    pub fn fetch(&self, pin: &str) -> Value {
        let unavailable = json!({"value":null,"version":0});
        if self.config["pin"] != pin {
            return unavailable;
        }
        let Ok(_permit) = SLOTS.try_acquire() else {
            return unavailable;
        };
        let Ok(mut last) = self.last.try_lock() else {
            return unavailable;
        };
        let previous = last.take();
        let Some(result) = self.refresh(previous) else {
            return unavailable;
        };
        *last = Some(result.clone());
        result
    }
    fn refresh(&self, previous: Option<Value>) -> Option<Value> {
        if previous.is_none() {
            let info = self.get("offers", "initial")?;
            if info["schema"] != "org.ozma.workspace-offers/1"
                || info["workspace"] != self.provider()["workspace"]
                || info["surface"] != self.provider()["surface"]
                || info["access"] != "read"
                || info["storage"] != "transient"
                || info["offers"] != json!([self.offer])
            {
                return None;
            }
        }
        let since = previous
            .as_ref()
            .and_then(|p| p["cursor"].as_str())
            .unwrap_or("initial");
        let data = self.get("readings", since)?;
        if data.is_null() {
            return previous;
        }
        let cursor = data["cursor"].as_str()?;
        let [reading] = data["readings"].as_array()?.as_slice() else {
            return None;
        };
        let value = reading.get("value")?;
        if cursor.len() != 64
            || !cursor.bytes().all(|b| b.is_ascii_hexdigit())
            || reading["id"] != self.offer["id"]
            || reading["source"] != self.offer["source"]
            || reading["measure"] != self.offer["measure"]
            || reading["type"].as_str().unwrap_or("literal-text") != self.offer["type"].as_str()?
            || (!value.is_null()
                && if self.offer["type"] == "integer" {
                    !value.is_u64()
                } else if self.offer["measure"]["statistic"] == "sustained-outside" {
                    !value.is_boolean()
                } else if self.offer["measure"]["statistic"] == "outside-count" {
                    let count = value.as_str()?.parse::<u64>().ok()?;
                    let limit = if self.offer["measure"].get("window").is_some() {
                        reading["sampleCount"].as_u64()?
                    } else {
                        self.offer["measure"]["retention"].as_u64()?
                    };
                    count > limit || count.to_string() != value.as_str()?
                } else if matches!(self.offer["type"].as_str(), Some("money" | "quantity")) {
                    !crate::api::valid_amount(value.as_str()?, &self.offer["measure"])
                } else {
                    value.as_str()?.len() > 512
                })
        {
            return None;
        }
        let mut result =
            json!({"cursor":cursor,"value":value,"version":reading["version"].as_u64()?});
        if self.offer["measure"]["freshness"].is_object() && !value.is_null() {
            let stamp = reading["observedAtMs"].as_u64()?;
            let end = crate::observations::checked_expiry(&self.offer["measure"], reading)?;
            result["expiresAtMs"] = json!(end);
            if self.offer["measure"].get("window").is_some() {
                result["firstObservedAtMs"] = reading["firstObservedAtMs"].clone();
                result["sampleCount"] = reading["sampleCount"].clone();
            }
            result["observedAtMs"] = json!(stamp);
            result["quality"] = reading["quality"].clone();
        }
        Some(result)
    }
}
