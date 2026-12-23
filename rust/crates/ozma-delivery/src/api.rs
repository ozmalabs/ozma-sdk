use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::path::Path;

pub type Reply = (u16, &'static str, Vec<u8>, Vec<(String, String)>);

fn response(
    status: u16,
    mime: &'static str,
    body: Vec<u8>,
    headers: Vec<(String, String)>,
) -> Reply {
    (status, mime, body, headers)
}
pub(crate) fn json_reply(status: u16, v: Value) -> Reply {
    response(
        status,
        "application/json",
        serde_json::to_vec(&v).unwrap_or_default(),
        vec![],
    )
}
pub(crate) fn ident(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 96
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}
fn fail(code: u16) -> Reply {
    json_reply(code, json!({"error":"request denied"}))
}

const DATA_BYTES: &[u8] =
    include_bytes!("../../../../python/ozma_sdk/contracts/workspace-data-v1.json");
pub(crate) static DATA: std::sync::LazyLock<(Value, String)> = std::sync::LazyLock::new(|| {
    (
        serde_json::from_slice(DATA_BYTES).expect("embedded workspace data contract"),
        format!("{:x}", Sha256::digest(DATA_BYTES)),
    )
});

pub(crate) fn collection_count(
    collection: &Value,
    provider: &Value,
    version: i64,
) -> Option<usize> {
    if version == 0 {
        return Some(0);
    }
    let docs = collection["files"].as_array()?;
    if provider["operation"] == "count-documents" {
        return Some(docs.len());
    }
    if provider["operation"] != "count-objects" {
        return None;
    }
    let field = provider["field"].as_str()?;
    let mut total = 0;
    for doc in docs {
        if doc["data"].is_null() {
            continue;
        }
        let objects = doc["data"][field].as_array()?;
        if !objects.iter().all(Value::is_object) {
            return None;
        }
        total += objects.len();
    }
    Some(total)
}

pub(crate) fn valid_amount(text: &str, measure: &Value) -> bool {
    let Some(scale) = measure["scale"].as_u64() else {
        return false;
    };
    let (precision, signed) = match measure["schema"].as_str() {
        Some("org.ozma.approved-budget/1") if scale <= 4 => (18 + scale, false),
        Some("org.ozma.data.quantity/1")
            if matches!(
                measure["provenance"].as_str(),
                Some("committed-cell" | "publisher")
            ) =>
        {
            let (Some(p @ 1..=38), Some(s)) =
                (measure["precision"].as_u64(), measure["signed"].as_bool())
            else {
                return false;
            };
            if scale >= p {
                return false;
            }
            (p, s)
        }
        _ => return false,
    };
    let text = if let Some(rest) = text.strip_prefix('-') {
        if !signed || !rest.bytes().any(|b| matches!(b, b'1'..=b'9')) {
            return false;
        }
        rest
    } else {
        text
    };
    let (whole, fraction) = text.split_once('.').unwrap_or((text, ""));
    (measure["freshness"] == "current" || measure["freshness"].is_object())
        && (1..=(precision - scale) as usize).contains(&whole.len())
        && (whole == "0" || !whole.starts_with('0'))
        && (scale > 0) == text.contains('.')
        && fraction.len() == scale as usize
        && whole
            .bytes()
            .chain(fraction.bytes())
            .all(|b| b.is_ascii_digit())
}

pub(crate) fn expiry(measure: &Value, stamp: u64, quality: &Value) -> Option<u64> {
    let policy = &measure["freshness"];
    let age @ 1000..=86400000 = policy["maxAgeMs"].as_u64()? else {
        return None;
    };
    if quality != &policy["quality"] || !matches!(quality.as_str(), Some("good" | "verified")) {
        return None;
    }
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .ok()?
        .as_millis() as u64;
    let end = stamp.checked_add(age)?;
    (stamp <= now && now < end).then_some(end)
}

fn literal_cell(collection: &Value, binding: &Value, column: &str) -> Option<String> {
    let mut docs = collection["files"]
        .as_array()?
        .iter()
        .filter(|d| d["slot"] == "primary");
    let doc = docs.next()?;
    if docs.next().is_some() {
        return None;
    }
    let row = usize::try_from(binding["row"].as_u64()?)
        .ok()?
        .checked_sub(1)?;
    let col = usize::try_from(binding[column].as_u64()?)
        .ok()?
        .checked_sub(1)?;
    let text = doc["data"]["cells"][row][col].as_str()?;
    (!text.is_empty() && text.len() <= 512 && !text.trim_start().starts_with('='))
        .then(|| text.to_owned())
}

#[derive(Default)]
pub struct Observation<'a> {
    pub remote: Option<(String, String, Value)>,
    pub delegation: Option<&'a str>,
    pub range: Option<&'a str>,
    pub sources: Vec<String>,
    pub wait_ms: u64,
}

pub fn dispatch(
    db: &mut Connection,
    root: &Path,
    user: &str,
    method: &str,
    target: &str,
    observation: &mut Observation<'_>,
    body: &[u8],
) -> Result<Reply, u16> {
    let range = observation.range;
    let (path, query) = target.split_once('?').unwrap_or((target, ""));
    if method == "POST" && path == "/settings" {
        if body.len() > 1024 {
            return Ok(fail(413));
        }
        if !query.is_empty() {
            return Ok(fail(400));
        }
        let request: Value = match serde_json::from_slice(body) {
            Ok(v) => v,
            Err(_) => return Ok(fail(400)),
        };
        let Some(obj) = request.as_object() else {
            return Ok(fail(400));
        };
        let Some(op) = obj.get("op").and_then(Value::as_str) else {
            return Ok(fail(400));
        };
        db.execute_batch("CREATE TABLE IF NOT EXISTS program_layout_settings (principal TEXT PRIMARY KEY, layout TEXT NOT NULL CHECK(layout IN ('native','office','docs')), version INTEGER NOT NULL CHECK(version >= 1))").map_err(|_| 500u16)?;
        if op == "read" {
            if obj.len() != 1 {
                return Ok(fail(400));
            }
            let value = db
                .query_row(
                    "SELECT layout,version FROM program_layout_settings WHERE principal=?",
                    [user],
                    |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)),
                )
                .optional()
                .map_err(|_| 500u16)?;
            let (layout, version) = value.unwrap_or_else(|| ("native".into(), 0));
            return Ok(json_reply(200, json!({"layout":layout,"version":version})));
        }
        if op != "write"
            || obj.len() != 3
            || !obj.contains_key("layout")
            || !obj.contains_key("expected_version")
        {
            return Ok(fail(400));
        }
        let Some(layout) = obj["layout"]
            .as_str()
            .filter(|s| ["native", "office", "docs"].contains(s))
        else {
            return Ok(fail(400));
        };
        let Some(version) = obj["expected_version"]
            .as_i64()
            .filter(|v| *v >= 0 && *v < i64::MAX)
        else {
            return Ok(fail(400));
        };
        let tx = db
            .transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)
            .map_err(|_| 500u16)?;
        let changed = if version == 0 {
            tx.execute("INSERT OR IGNORE INTO program_layout_settings(principal,layout,version) VALUES(?,?,1)", (user,layout))
        } else {
            tx.execute("UPDATE program_layout_settings SET layout=?,version=version+1 WHERE principal=? AND version=?", (layout,user,version))
        }.map_err(|_| 500u16)?;
        if changed != 1 {
            return Ok(fail(409));
        }
        tx.commit().map_err(|_| 500u16)?;
        return Ok(json_reply(
            200,
            json!({"layout":layout,"version":version+1}),
        ));
    }
    let param = |key: &str| -> Option<&str> {
        query
            .split('&')
            .filter_map(|p| p.split_once('='))
            .find(|(k, _)| *k == key)
            .map(|(_, v)| v)
    };
    let get = method == "GET";
    if observation.delegation.is_some()
        && (!get
            || path != "/plan"
            || query.split('&').filter(|p| p.starts_with("app=")).count() != 1
            || !matches!(param("view"), Some("offers" | "readings"))
            || ["app", "surface", "binding"]
                .iter()
                .any(|k| !param(k).is_some_and(ident)))
    {
        return Err(403);
    }
    if method == "POST" && target == "/maintenance/control" {
        return crate::incidents::control(db, user, body);
    }
    if method == "POST" && target == "/incidents/ack" {
        return crate::incidents::acknowledge(db, user, body);
    }
    if get && (path == "/" || path == "/plan" || path == "/login") {
        let request_target = target;
        let appid = match param("app") {
            Some(v) if !v.is_empty() => v.to_owned(),
            _ => db
                .query_row("SELECT home FROM users WHERE name=?", [user], |r| {
                    r.get::<_, String>(0)
                })
                .map_err(|_| 404u16)?,
        };
        let appid = appid.as_str();
        let offset = match param("offset").unwrap_or("0").parse::<i64>() {
            Ok(n) if n >= 0 => n,
            _ => return Ok(fail(400)),
        };
        if !ident(appid) {
            return Ok(fail(400));
        }
        let (kind,pin,key) = match db.query_row("SELECT a.kind,a.pin,a.resource FROM apps a JOIN grants g ON g.app=a.id WHERE g.name=? AND a.id=?", (user,appid), |r| Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?))) { Ok(x)=>x, Err(_)=>return Ok(fail(403)) };
        let (mut app, mut revision, generation) = crate::pack::manifest(root, &pin, &key)?;
        if observation.delegation.is_some() && kind != "workspace" {
            return Err(403);
        }
        if app.get("id").and_then(Value::as_str) != Some(appid)
            || app.get("kind").and_then(Value::as_str) != Some(kind.as_str())
        {
            return Ok(fail(502));
        }
        let mut workspace = None;
        let mut readings = Vec::new();
        if kind == "workspace" {
            if query
                .split('&')
                .filter(|p| p.starts_with("surface="))
                .count()
                > 1
            {
                return Err(400);
            }
            let connection = &mut *db;
            let db = connection.transaction().map_err(|_| 503u16)?;
            let mut lifetime = 10000;
            if let Some(digest) = observation.delegation {
                let seconds:i64=db.query_row("SELECT t.expires-unixepoch() FROM reading_tokens t JOIN users u ON t.name=u.name WHERE t.digest=? AND t.name=? AND t.workspace=? AND t.surface=? AND t.binding=? AND t.pin=? AND t.expires>unixepoch()",(digest,user,appid,param("surface"),param("binding"),&pin),|r|r.get(0)).map_err(|_|403u16)?;
                lifetime = seconds.min(10) as u64 * 1000;
            }
            if user == "guest"
                || ozma_authority::granted_pin(&db, user, appid, "workspace")?.as_deref()
                    != Some(&pin)
            {
                return Err(403);
            }
            let members = app["composition"]["members"]
                .as_array()
                .filter(|v| (2..=12).contains(&v.len()))
                .ok_or(502u16)?;
            let mut surfaces = Vec::new();
            let mut authorized = std::collections::HashMap::new();
            let mut selected = None;
            for m in members {
                let id = m["id"].as_str().filter(|s| ident(s)).ok_or(502u16)?;
                let target = m["target"].as_str().ok_or(502u16)?;
                let resource = format!("surface:{appid}:{id}");
                let title:Option<String>=db.query_row("SELECT title FROM apps JOIN grants ON app=id WHERE name=? AND id=? AND resource=? AND pin=? AND kind='document' AND capability='document'",(user,target,&resource,&pin),|r|r.get(0)).optional().map_err(|_|503u16)?;
                if let Some(title) = title {
                    authorized.insert(id, target);
                    surfaces.push(json!({"id":id,"title":title}));
                    if selected.is_none() && param("surface").is_none_or(|s| s == id) {
                        selected = Some((id, resource, target));
                    }
                }
            }
            let (id, resource, target) = selected.ok_or(403u16)?;
            let (child, rev, _) = crate::pack::manifest(root, &pin, &resource)?;
            if child["id"] != target || child["kind"] != "document" {
                return Err(502);
            }
            let mut scope = json!({"id":appid,"title":app["title"],"revision":revision,"application":app["application"],"intent":app["intent"],"selected":id,"surfaces":surfaces});
            let mut cursor = None;
            let composition = &app["composition"];
            if composition.get("dataContract").is_some()
                && (composition["dataContract"] != DATA.0["schema"]
                    || composition["dataRevision"] != DATA.1.as_str())
            {
                return Err(409);
            }
            let mut bindings: Vec<_> = composition["bindings"]
                .as_array()
                .into_iter()
                .flatten()
                .collect();
            let requested =
                param("binding").filter(|_| matches!(param("view"), Some("readings" | "offers")));
            let route = |key| crate::routes::find(user, appid, id, key);
            if observation.delegation.is_some() && requested.and_then(route).is_some() {
                return Err(403);
            }
            if ["binding", "view", "since"].iter().any(|key| {
                query
                    .split('&')
                    .filter(|p| p.split('=').next() == Some(*key))
                    .count()
                    > 1
            }) || (param("binding").is_some() && !requested.is_some_and(ident))
            {
                return Err(400);
            }
            if param("view") == Some("offers") || requested.is_some() {
                bindings.retain(|b| {
                    b["source"]
                        .as_str()
                        .is_some_and(|src| authorized.contains_key(src))
                        && b["targets"]
                            .as_array()
                            .is_some_and(|ts| ts.iter().any(|t| t == id))
                        && requested.is_none_or(|key| b["id"] == key)
                });
                if requested.is_some() && bindings.is_empty() {
                    return Err(403);
                }
                if param("view") == Some("offers") {
                    let watch = composition["watchReadings"] == "prefer-owner"
                        && !bindings.iter().any(|b| {
                            (b["measure"]["freshness"].is_object()
                                && b["measure"]["provenance"] != "publisher")
                                || b["id"].as_str().and_then(route).is_some()
                        });
                    let offers:Vec<_>=bindings.iter().map(|b|json!({"id":b["id"],"source":b["source"],"type":b["type"],"measure":b["measure"]})).collect();
                    return Ok(json_reply(
                        200,
                        json!({"schema":"org.ozma.workspace-offers/1","principal":user,"pin":pin,"workspace":appid,"surface":id,"revision":rev,"app":target,"access":"read","storage":"transient","watch":watch,"offers":offers}),
                    ));
                }
                if bindings.is_empty() {
                    return Err(403);
                }
            }
            let routed: Vec<_> = bindings
                .iter()
                .filter(|b| {
                    b["source"]
                        .as_str()
                        .is_some_and(|src| authorized.contains_key(src))
                        && b["targets"]
                            .as_array()
                            .is_some_and(|ts| ts.iter().any(|t| t == id))
                })
                .filter_map(|b| route(b["id"].as_str()?))
                .collect();
            if !routed.is_empty() && observation.remote.is_none() {
                drop(db);
                let result = crate::routes::fetch(&routed, &pin).ok_or(502u16)?;
                observation.remote = Some((pin, id.to_owned(), result));
                return dispatch(
                    connection,
                    root,
                    user,
                    method,
                    request_target,
                    observation,
                    body,
                );
            }
            if observation
                .remote
                .as_ref()
                .is_some_and(|(p, s, _)| p != &pin || s != id)
            {
                return Err(409);
            }
            let remote = |key: &str| observation.remote.as_ref().and_then(|(_, _, v)| v.get(key));
            if composition["bindings"].is_array() {
                if bindings.len() > 16 {
                    return Err(502);
                }
                let timed = bindings.iter().any(|b| {
                    b["measure"]["freshness"].is_object()
                        && b["source"]
                            .as_str()
                            .is_some_and(|s| authorized.contains_key(s))
                        && b["targets"]
                            .as_array()
                            .is_some_and(|ts| ts.iter().any(|t| t == id))
                });
                let mut complete = true;
                let watchable = !bindings.iter().any(|b| {
                    b["measure"]["freshness"].is_object()
                        && b["measure"]["provenance"] != "publisher"
                        && b["targets"]
                            .as_array()
                            .is_some_and(|ts| ts.iter().any(|t| t == id))
                        && b["source"]
                            .as_str()
                            .is_some_and(|s| authorized.contains_key(s))
                });
                if let (Some("readings"), Some(since)) = (param("view"), param("since")) {
                    // Preserve binding order for identical cursors on both hosts.
                    let mut heads: Vec<(&str, Option<String>)> = Vec::new();
                    for b in &bindings {
                        let source = b["source"].as_str().ok_or(502u16)?;
                        let Some(source_id) = authorized.get(source) else {
                            continue;
                        };
                        if heads.iter().any(|(s, _)| *s == source)
                            || !b["targets"]
                                .as_array()
                                .is_some_and(|ts| ts.iter().any(|t| t == id))
                        {
                            continue;
                        }
                        let scope = json!([user, source_id]).to_string();
                        let head=db.query_row("SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1",[scope],|r|r.get(0)).optional().map_err(|_|503u16)?;
                        heads.push((source, head));
                        if watchable
                            && routed.is_empty()
                            && composition["watchReadings"] == "prefer-owner"
                            && param("watch") == Some("1")
                        {
                            observation.sources.push((*source_id).to_owned());
                            observation.wait_ms = composition["refreshMs"]
                                .as_u64()
                                .unwrap_or_default()
                                .min(lifetime);
                        }
                    }
                    let mut identity = json!([user, pin, resource, heads]);
                    if composition["countPolicy"]["providers"]
                        .as_array()
                        .is_some_and(|ps| ps.iter().any(|p| p == "worker"))
                    {
                        let mut published = Vec::new();
                        if db.table_exists(None, "count_worker").map_err(|_| 503u16)? {
                            let mut stmt=db.prepare("SELECT app,measure,point FROM count_worker WHERE name=? AND app=? AND pin=? AND revision=? ORDER BY measure").map_err(|_|503u16)?;
                            for (src, _) in heads {
                                let rows = stmt
                                    .query_map((user, authorized[src], &pin, &DATA.1), |r| {
                                        Ok([r.get::<_, String>(0)?, r.get(1)?, r.get(2)?])
                                    })
                                    .map_err(|_| 503u16)?;
                                for row in rows {
                                    published.push(row.map_err(|_| 503u16)?);
                                }
                            }
                        }
                        identity
                            .as_array_mut()
                            .ok_or(502u16)?
                            .push(json!(published));
                    }
                    if let Some(key) = requested {
                        identity.as_array_mut().ok_or(502u16)?.push(json!(key));
                    }
                    for route in &routed {
                        let result =
                            remote(route.binding().as_str().ok_or(502u16)?).ok_or(409u16)?;
                        complete &= result["cursor"].is_string();
                        identity.as_array_mut().ok_or(502u16)?.push(json!([
                            "remote",
                            route.binding(),
                            result["cursor"]
                        ]));
                    }
                    let current = format!("{:x}", Sha256::digest(identity.to_string().as_bytes()));
                    if !timed && since == current && complete {
                        return Ok(response(204, "application/octet-stream", vec![], vec![]));
                    }
                    cursor = Some(current);
                }
                let mut snapshots = std::collections::HashMap::new();
                let policy = &composition["countPolicy"];
                let providers = policy["providers"]
                    .as_array()
                    .or_else(|| composition["countProviders"].as_array());
                let budget = policy["maxCollectionBytes"].as_i64().unwrap_or(1048576);
                'binding: for b in bindings {
                    let source = b["source"].as_str().ok_or(502u16)?;
                    if source == id && b["document"] == "primary" {
                        scope["documentSlot"] = json!("primary");
                    }
                    if !b["targets"]
                        .as_array()
                        .is_some_and(|ts| ts.iter().any(|t| t == id))
                    {
                        continue;
                    }
                    let Some(target) = authorized.get(source) else {
                        continue;
                    };
                    if b["access"] != "read" {
                        return Err(502);
                    }
                    let key = b["id"].as_str().ok_or(502u16)?;
                    if route(key).is_some() {
                        let result = remote(key).ok_or(409u16)?;
                        let mut reading = json!({"id":b["id"],"label":b["label"],"source":source,"type":b["type"],"measure":b["measure"],"provider":"remote","value":result["value"],"version":result["version"]});
                        if b["measure"]["freshness"].is_object() && !result["value"].is_null() {
                            if let Some(end) =
                                crate::observations::checked_expiry(&b["measure"], result)
                            {
                                if b["measure"].get("window").is_some() {
                                    reading["firstObservedAtMs"] =
                                        result["firstObservedAtMs"].clone();
                                    reading["sampleCount"] = result["sampleCount"].clone();
                                }
                                reading["observedAtMs"] = result["observedAtMs"].clone();
                                reading["quality"] = result["quality"].clone();
                                reading["expiresAtMs"] = json!(end);
                            } else {
                                reading["value"] = Value::Null;
                            }
                        }
                        readings.push(reading);
                        continue;
                    }
                    if b["type"] == "quantity" && b["measure"]["provenance"] == "publisher" {
                        if b["input"].as_str().and_then(route).is_some() {
                            readings.push(json!({"id":b["id"],"label":b["label"],"source":source,"type":"quantity","measure":b["measure"],"provider":"unavailable","value":null,"version":0}));
                        } else {
                            let mut reading = crate::observations::read(&db, user, appid, &pin, b)?;
                            if b.get("incident").is_some() && observation.delegation.is_none() {
                                if let Some(info) =
                                    crate::incidents::latest(&db, [user, appid, &pin, key])?
                                {
                                    reading["incident"] = info;
                                }
                            }
                            readings.push(reading);
                        }
                        continue;
                    }
                    if let Some(order) = providers.filter(|_| b["type"] == "integer") {
                        let measure = b["measure"].as_str().ok_or(502u16)?;
                        let mut collection = false;
                        for provider in order {
                            let table = match provider.as_str() {
                                Some("worker") => "count_worker",
                                Some("summary") => "count_summary",
                                Some("collection") => {
                                    let size:i64=db.query_row("SELECT length(CAST(value AS BLOB)) FROM state WHERE name=? AND app=?",(user,target),|r|r.get(0)).optional().map_err(|_|503u16)?.unwrap_or_default();
                                    if size <= budget {
                                        collection = true;
                                        break;
                                    }
                                    continue;
                                }
                                _ => return Err(502),
                            };
                            if !db.table_exists(None, table).map_err(|_| 503u16)? {
                                continue;
                            }
                            let scope = json!([user, target]).to_string();
                            let row:Option<(i64,Option<i64>)>=db.query_row(&format!("SELECT c.version,c.total FROM {table} c
                            JOIN state s ON s.name=c.name AND s.app=c.app AND s.version=c.version
                            WHERE c.name=? AND c.app=? AND c.measure=? AND c.pin=? AND c.revision=?
                            AND c.point=(SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1)"),
                            (user,target,measure,&pin,&DATA.1,scope),|r|Ok((r.get(0)?,r.get(1)?))).optional().map_err(|_|503u16)?;
                            if let Some((version, value)) = row {
                                readings.push(json!({"id":b["id"],"label":b["label"],"source":source,"version":version,"type":"integer","measure":measure,"value":value,"provider":provider}));
                                continue 'binding;
                            }
                        }
                        if !collection {
                            let version: i64 = db
                                .query_row(
                                    "SELECT version FROM state WHERE name=? AND app=?",
                                    (user, target),
                                    |r| r.get(0),
                                )
                                .optional()
                                .map_err(|_| 503u16)?
                                .unwrap_or_default();
                            readings.push(json!({"id":b["id"],"label":b["label"],"source":source,"version":version,"type":"integer","measure":measure,"value":null,"provider":"unavailable"}));
                            continue;
                        }
                    }
                    if let std::collections::hash_map::Entry::Vacant(entry) =
                        snapshots.entry(source)
                    {
                        let (version, raw): (i64, String) = db
                            .query_row(
                                "SELECT version,value FROM state WHERE name=? AND app=?",
                                (user, target),
                                |r| Ok((r.get(0)?, r.get(1)?)),
                            )
                            .optional()
                            .map_err(|_| 503u16)?
                            .unwrap_or_default();
                        entry.insert((version, serde_json::from_str(&raw).unwrap_or(Value::Null)));
                    }
                    let (version, collection) = &snapshots[source];
                    let mut reading =
                        json!({"id":b["id"],"label":b["label"],"source":source,"version":version});
                    match (b["type"].as_str(), b["measure"].as_str()) {
                        (Some("money" | "quantity"), None) if b["document"] == "primary" => {
                            reading["type"] = b["type"].clone();
                            reading["measure"] = b["measure"].clone();
                            reading["value"] = json!(literal_cell(collection, b, "column")
                                .filter(|s| valid_amount(s, &b["measure"])));
                            if b["measure"]["freshness"].is_object() && !reading["value"].is_null()
                            {
                                let quality = json!(literal_cell(collection, b, "qualityColumn"));
                                let stamp = literal_cell(collection, b, "timestampColumn")
                                    .and_then(|s| {
                                        s.parse::<u64>()
                                            .ok()
                                            .filter(|n| *n > 0 && n.to_string() == s)
                                    });
                                if let Some(end) =
                                    stamp.and_then(|s| expiry(&b["measure"], s, &quality))
                                {
                                    reading["observedAtMs"] = json!(stamp);
                                    reading["quality"] = quality;
                                    reading["expiresAtMs"] = json!(end);
                                } else {
                                    reading["value"] = Value::Null;
                                }
                            }
                        }
                        (Some("literal-text"), None) if b["document"] == "primary" => {
                            reading["value"] = json!(literal_cell(collection, b, "column"))
                        }
                        (Some("integer"), Some(measure)) => {
                            let provider = &DATA.0["providers"][measure];
                            if provider["type"] != b["type"] || DATA.0["access"] != b["access"] {
                                return Err(502);
                            }
                            reading["value"] =
                                json!(collection_count(collection, provider, *version));
                            reading["measure"] = json!(measure);
                            if providers.is_some() {
                                reading["provider"] = json!("collection");
                            }
                            reading["type"] = json!("integer");
                        }
                        _ => return Err(502),
                    }
                    readings.push(reading);
                }
                let retry = readings
                    .iter_mut()
                    .filter_map(|r| r.as_object_mut()?.remove("retryAtMs")?.as_u64())
                    .min();
                if let Some(base) = cursor.as_ref().filter(|_| timed) {
                    if let Some(end) = readings
                        .iter()
                        .filter_map(|r| r["expiresAtMs"].as_u64())
                        .chain(retry)
                        .min()
                    {
                        let now = std::time::SystemTime::now()
                            .duration_since(std::time::UNIX_EPOCH)
                            .map_err(|_| 503u16)?
                            .as_millis() as u64;
                        observation.wait_ms =
                            observation.wait_ms.min(end.saturating_sub(now).max(1));
                    }
                    let stamps: Vec<_> = readings
                        .iter()
                        .filter(|r| r["measure"]["freshness"].is_object())
                        .map(|r| {
                            if let Some(i) = r.get("incident") {
                                json!([
                                    r["id"],
                                    r["observedAtMs"],
                                    [
                                        i["id"],
                                        i["recoveredVersion"],
                                        i["acknowledgedAtMs"],
                                        i["canAcknowledge"],
                                        i["job"]
                                    ],
                                    r["firstObservedAtMs"],
                                    r["sampleCount"],
                                    r["version"]
                                ])
                            } else if r["measure"].get("window").is_some() {
                                json!([
                                    r["id"],
                                    r["observedAtMs"],
                                    r["firstObservedAtMs"],
                                    r["sampleCount"],
                                    r["version"]
                                ])
                            } else if r["measure"]["provenance"] == "publisher" {
                                json!([r["id"], r["observedAtMs"], r["version"]])
                            } else {
                                json!([r["id"], r["observedAtMs"]])
                            }
                        })
                        .collect();
                    let current = format!(
                        "{:x}",
                        Sha256::digest(json!([base, stamps]).to_string().as_bytes())
                    );
                    if complete && param("since") == Some(current.as_str()) {
                        return Ok(response(204, "application/octet-stream", vec![], vec![]));
                    }
                    cursor = Some(current);
                }
            }
            if param("view") == Some("readings") {
                let mut result = json!({"principal":user,"pin":pin,"revision":rev,"app":target,"readings":readings});
                if let Some(cursor) = cursor {
                    result["cursor"] = json!(cursor);
                }
                return Ok(json_reply(200, result));
            }
            workspace = Some(scope);
            app = child;
            revision = rev;
        } else if key.starts_with("surface:")
            || param("surface").is_some()
            || matches!(param("view"), Some("readings" | "offers"))
        {
            return Err(403);
        }
        let mut stmt=db.prepare("SELECT a.id,a.title FROM grants g JOIN apps a ON a.id=g.app WHERE g.name=? AND a.resource NOT LIKE 'surface:%' ORDER BY a.id LIMIT 101 OFFSET ?").map_err(|_|503u16)?;
        let rows = stmt
            .query_map((user, offset), |r| {
                Ok(json!({"id":r.get::<_,String>(0)?,"title":r.get::<_,String>(1)?}))
            })
            .map_err(|_| 503u16)?;
        let apps: Vec<Value> = rows.collect::<Result<_, _>>().map_err(|_| 503u16)?;
        let mut plan = json!({"schema":"org.ozma.delivery/1","app":app,"apps":apps.iter().take(100).cloned().collect::<Vec<_>>(),"more":apps.len()>100,"offset":offset,"principal":user,"revision":revision,"generation":generation,"pin":pin});
        if let Some(workspace) = workspace {
            plan["workspace"] = workspace;
        }
        if !readings.is_empty() {
            plan["readings"] = json!(readings);
        }
        if matches!(
            kind.as_str(),
            "writer" | "sheets" | "slides" | "canvas" | "draw"
        ) && app["intent"]["groups"].as_array().is_none_or(Vec::is_empty)
        {
            plan["legacyCommands"] = serde_json::from_str(include_str!(
                "../../../../python/ozma_sdk/contracts/document-commands.json"
            ))
            .map_err(|_| 503u16)?;
        }
        if matches!(
            kind.as_str(),
            "writer" | "sheets" | "slides" | "canvas" | "draw" | "notes" | "markdown"
        ) && app["intent"]["extensions"]
            .get("org.ozma.document-save/1")
            .is_none()
        {
            plan["legacySave"] = serde_json::from_str(include_str!(
                "../../../../python/ozma_sdk/contracts/document-save.json"
            ))
            .map_err(|_| 503u16)?;
        }
        return Ok(json_reply(200, plan));
    }
    let pieces: Vec<&str> = path.trim_start_matches('/').split('/').collect();
    if pieces.len() < 2
        || !matches!(pieces[0], "resource" | "state" | "invoke" | "changes")
        || !ident(pieces[1])
    {
        return Ok(fail(404));
    }
    let op = pieces[0];
    let appid = pieces[1];
    let (kind,pin,key,cap): (String,String,String,Option<String>)=match db.query_row("SELECT a.kind,a.pin,a.resource,g.capability FROM apps a JOIN grants g ON g.app=a.id WHERE g.name=? AND a.id=?",(user,appid),|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))) {Ok(x)=>x,Err(_)=>return Ok(fail(403))};
    if op == "resource" && get {
        if pieces.len() < 3 || pieces[2..].iter().any(|p| !ident(p)) {
            return Ok(fail(404));
        }
        let rel = pieces[2..].join("/");
        let (app, _, _) = crate::pack::manifest(root, &pin, &key)?;
        if !app
            .get("files")
            .and_then(Value::as_array)
            .is_some_and(|fs| {
                fs.iter()
                    .any(|f| f.get("path").and_then(Value::as_str) == Some(&rel))
            })
        {
            return Ok(fail(404));
        }
        let (data, cr) = crate::pack::resource(root, &pin, &format!("file:{appid}:{rel}"), range)?;
        let mut h = vec![("Accept-Ranges".into(), "bytes".into())];
        if let Some(v) = cr {
            h.push(("Content-Range".into(), v));
        }
        return Ok(response(
            if range.is_some() { 206 } else { 200 },
            if rel.ends_with(".png") {
                "image/png"
            } else {
                "text/plain; charset=utf-8"
            },
            data,
            h,
        ));
    }
    if pieces.len() != 2 || user == "guest" || cap.as_deref() != Some(kind.as_str()) {
        return Ok(fail(403));
    }
    if op == "changes" && get {
        let after = param("after")
            .unwrap_or("0")
            .parse::<i64>()
            .map_err(|_| 400u16)?;
        if after < 0 {
            return Err(400);
        }
        return Ok(json_reply(
            200,
            crate::state::changes(db, user, appid, after)?,
        ));
    }
    let allowed_state = [
        "notes", "markdown", "draw", "writer", "sheets", "slides", "canvas", "contacts",
        "calendar", "document",
    ];
    if op == "state" && allowed_state.contains(&kind.as_str()) {
        if method == "GET" {
            let value = db
                .query_row(
                    "SELECT version,value FROM state WHERE name=? AND app=?",
                    (user, appid),
                    |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)),
                )
                .optional()
                .map_err(|_| 503u16)?;
            let (version, value) = value.unwrap_or((0, String::new()));
            return Ok(json_reply(200, json!({"version":version,"value":value})));
        }
        if method == "PUT" {
            let (_, revision, _) = crate::pack::manifest(root, &pin, &key)?;
            let value = crate::state::put(db, user, appid, &kind, &pin, &revision, body)?;
            return Ok(json_reply(200, value));
        }
        return Ok(fail(403));
    }
    if method != "POST" {
        return Ok(fail(403));
    }
    if op != "invoke" || kind != appid || !matches!(appid, "draw" | "admin") {
        return Ok(fail(403));
    }
    if body.len() > 131_072 {
        return Ok(fail(413));
    }
    let val: Value = match serde_json::from_slice(body) {
        Ok(v) => v,
        Err(_) => return Ok(fail(400)),
    };
    let obj = match val.as_object() {
        Some(o)
            if o.len() == 4
                && o.contains_key("principal")
                && o.contains_key("revision")
                && o.contains_key("operation")
                && o.contains_key("args") =>
        {
            o
        }
        _ => return Ok(fail(400)),
    };
    if obj["principal"].as_str() != Some(user)
        || !obj["args"].is_object()
        || obj["operation"].as_str().is_none()
    {
        return Ok(fail(403));
    }
    let (_, revision, _) = crate::pack::manifest(root, &pin, &key)?;
    if obj["revision"].as_str() != Some(&revision) {
        return Ok(fail(409));
    }
    let operation = obj["operation"].as_str().unwrap();
    if appid == "admin" {
        return crate::admin::invoke(db, user, &pin, operation, &obj["args"])
            .map(|v| json_reply(200, v));
    }
    if !["live", "edit", "control"].contains(&operation) {
        return Ok(fail(404));
    }
    match ozma_projections::handle(
        db,
        json!({"user":user,"pin":pin,"operation":operation,"args":obj["args"]}),
    ) {
        Ok(mut v) => {
            if let Some(obj) = v.as_object_mut() {
                obj.insert("principal".into(), json!(user));
                obj.insert("revision".into(), json!(revision));
            }
            Ok(json_reply(200, v))
        }
        Err(e) => Ok(fail(e)),
    }
}
