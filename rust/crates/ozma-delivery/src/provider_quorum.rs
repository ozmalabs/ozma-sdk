//! Explicit etcd v3 quorum mode. State and decisions use one CAS domain.
use base64::{engine::general_purpose::STANDARD, Engine as _};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Debug)]
pub struct Quorum {
    pub installation: String,
    pub owner: String,
    pub pin: String,
    pub capacity: i64,
    pub ledger: String,
    epoch: i64,
    config: Value,
}

fn hex64(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
fn canonical(v: &Value) -> Result<String, String> {
    match v {
        Value::Object(m) => {
            let mut entries: Vec<_> = m.iter().collect();
            entries.sort_by(|a, b| a.0.cmp(b.0));
            Ok(format!(
                "{{{}}}",
                entries
                    .into_iter()
                    .map(|(k, v)| Ok(format!(
                        "{}:{}",
                        serde_json::to_string(k).map_err(|e| e.to_string())?,
                        canonical(v)?
                    )))
                    .collect::<Result<Vec<_>, String>>()?
                    .join(",")
            ))
        }
        Value::Array(a) => Ok(format!(
            "[{}]",
            a.iter()
                .map(canonical)
                .collect::<Result<Vec<_>, _>>()?
                .join(",")
        )),
        _ => serde_json::to_string(v).map_err(|e| e.to_string()),
    }
}
impl Quorum {
    pub fn load(path: &str) -> Result<Self, String> {
        let config: Value = serde_json::from_slice(&crate::quorum_transport::read(path)?)
            .map_err(|e| e.to_string())?;
        let installation = config["installation"]
            .as_str()
            .ok_or("invalid identity")?
            .to_owned();
        let owner = config["owner"]
            .as_str()
            .ok_or("invalid identity")?
            .to_owned();
        let pin = config["pin"].as_str().ok_or("invalid scope")?.to_owned();
        let capacity = config["capacity"].as_i64().ok_or("invalid scope")?;
        let epoch = config["epoch"].as_i64().ok_or("invalid identity")?;
        let ledger = config["ledger"]
            .as_str()
            .ok_or("invalid ledger")?
            .to_owned();
        let endpoints = config["endpoints"]
            .as_array()
            .ok_or("invalid gateway list")?;
        if !hex64(&installation)
            || !hex64(&owner)
            || !hex64(&pin)
            || !(1..i64::MAX).contains(&epoch)
        {
            return Err("invalid identity".into());
        }
        if !(1..=1024).contains(&capacity) {
            return Err("invalid scope".into());
        }
        if endpoints.is_empty()
            || endpoints.len() > 7
            || endpoints.iter().any(|x| x.as_str().is_none())
        {
            return Err("invalid gateway list".into());
        }
        Ok(Self {
            installation,
            owner,
            pin,
            capacity,
            ledger,
            epoch,
            config,
        })
    }
    fn key(&self, suffix: &str) -> String {
        STANDARD.encode(format!("/ozma/provider/v1/{}/{suffix}", self.installation))
    }
    fn read(&self, suffix: &str) -> Result<(Option<Value>, i64), String> {
        let r = crate::quorum_transport::post(
            &self.config,
            "/v3/kv/range",
            &json!({"key":self.key(suffix)}),
        )?;
        if r["header"]["revision"]
            .as_str()
            .and_then(|v| v.parse::<i64>().ok())
            .or_else(|| r["header"]["revision"].as_i64())
            .is_none_or(|n| n <= 0)
        {
            return Err("invalid etcd response".into());
        }
        let Some(kv) = r["kvs"].as_array().and_then(|a| a.first()) else {
            if r.get("count").is_some_and(|c| c != "0" && c != 0)
                || r.get("kvs").is_some_and(|v| !v.is_array())
            {
                return Err("invalid empty range".into());
            }
            return Ok((None, 0));
        };
        if kv["key"] != self.key(suffix) {
            return Err("wrong response key".into());
        }
        let bytes = STANDARD
            .decode(kv["value"].as_str().ok_or("invalid etcd response")?)
            .map_err(|e| e.to_string())?;
        let value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
        let rev = kv["mod_revision"]
            .as_str()
            .and_then(|x| x.parse().ok())
            .or_else(|| kv["mod_revision"].as_i64())
            .filter(|n| *n > 0)
            .ok_or("invalid etcd response")?;
        Ok((Some(value), rev))
    }
    fn commit(&self, rev: i64, changes: &[(&str, Value)]) -> Result<bool, String> {
        let mut compare =
            vec![json!({"key":self.key("state"),"target":"MOD","mod_revision":rev.to_string()})];
        let mut success = Vec::new();
        for (key, value) in changes {
            if *key != "state" {
                compare.push(json!({"key":self.key(key),"target":"VERSION","version":"0"}));
            }
            success.push(json!({"request_put":{"key":self.key(key),"value":STANDARD.encode(canonical(value)?.as_bytes())}}));
        }
        Ok(crate::quorum_transport::post(
            &self.config,
            "/v3/kv/txn",
            &json!({"compare":compare,"success":success,"failure":[]}),
        )?["succeeded"]
            == true)
    }
    pub fn activate(&self) -> Result<Value, String> {
        let (mut state, rev) = self.read("state")?;
        let mut s = if let Some(v) = state.take() {
            v
        } else {
            if self.epoch != 1 {
                return Err("expected initial epoch".into());
            }
            json!({"pin":self.pin,"capacity":self.capacity,"used":0,"epoch":0})
        };
        if !s["used"]
            .as_i64()
            .is_some_and(|n| (0..=self.capacity).contains(&n))
            || s["pin"] != self.pin
            || s["capacity"] != self.capacity
            || s["epoch"].as_i64() != Some(self.epoch - 1)
        {
            return Err("stale promotion".into());
        }
        s["owner"] = json!(self.owner);
        s["epoch"] = json!(self.epoch);
        if !self.commit(rev, &[("state", s.clone())])? {
            return Err("lost promotion race".into());
        }
        Ok(s)
    }
    fn active(&self) -> Result<(Value, i64), String> {
        let (s, rev) = self.read("state")?;
        let s = s.ok_or("inactive provider")?;
        if !s["used"]
            .as_i64()
            .is_some_and(|n| (0..=self.capacity).contains(&n))
            || s["owner"] != self.owner
            || s["epoch"] != self.epoch
            || s["pin"] != self.pin
            || s["capacity"] != self.capacity
        {
            return Err("inactive provider".into());
        }
        Ok((s, rev))
    }
    pub fn remaining(&self) -> Result<i64, String> {
        let (s, _) = self.active()?;
        Ok(self.capacity - s["used"].as_i64().ok_or("invalid state")?)
    }
    pub fn decide(&self, d: &Value, action: &str) -> Result<(u16, Value), String> {
        if !matches!(action, "lookup" | "submit" | "cancel") {
            return Err("unknown action".into());
        }
        let id = d["id"].as_str().ok_or("missing identity")?;
        let key = format!("decisions/{id}");
        for _ in 0..4 {
            let (mut state, rev) = self.active()?;
            let (old, _) = self.read(&key)?;
            if let Some(old) = old {
                self.active()?;
                return Ok(if old["descriptor"] == *d {
                    (200, old["receipt"].clone())
                } else {
                    (409, Value::Null)
                });
            }
            if action == "lookup" {
                return Ok((204, Value::Null));
            }
            let used = state["used"].as_i64().ok_or("invalid state")?;
            if used >= self.capacity {
                return Ok((507, Value::Null));
            }
            let cancel = action == "cancel";
            let digest = format!("{:x}", Sha256::digest(canonical(d)?.as_bytes()));
            let mut receipt = json!({"schema":if cancel{"org.ozma.maintenance-cancellation/1"}else{"org.ozma.maintenance-receipt/1"},"provider":"remote-ledger","id":id,"status":if cancel{"cancelled"}else{"accepted"},"reference":digest});
            let ms = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(|e| e.to_string())?
                .as_millis();
            receipt[if cancel {
                "cancelledAtMs"
            } else {
                "acceptedAtMs"
            }] = json!(ms);
            state["used"] = json!(used + 1);
            if self.commit(
                rev,
                &[
                    ("state", state),
                    (key.as_str(), json!({"descriptor":d,"receipt":receipt})),
                ],
            )? {
                return Ok((200, receipt));
            }
        }
        Err("contention".into())
    }
}
