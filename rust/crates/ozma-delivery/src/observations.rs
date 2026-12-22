//! Publish-only tokens select the destination; callers cannot supply a route.
use crate::api::{expiry, json_reply, valid_amount, Reply};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};

pub fn publish(db: &mut Connection, digest: &str, body: &[u8]) -> Result<Reply, u16> {
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    let (raw,previous,version,user,source):(String,u64,u64,String,String)=tx.query_row("SELECT measure,stamp,version,name,source_app FROM observations o
        WHERE digest=? AND expires>unixepoch() AND 3=(SELECT count(*) FROM grants g JOIN apps a ON a.id=g.app
        WHERE g.name=o.name AND a.pin=o.pin AND g.capability=a.kind AND ((a.id=o.workspace AND a.kind='workspace')
        OR (a.id IN(o.source_app,o.target_app) AND a.kind='document')))",[digest],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).map_err(|_|403u16)?;
    let m: Value = serde_json::from_str(&raw).map_err(|_| 503u16)?;
    let sample: Value = serde_json::from_slice(body).map_err(|_| 400u16)?;
    let stamp = sample["observedAtMs"].as_u64().ok_or(400u16)?;
    let value = sample["value"].as_str().ok_or(400u16)?;
    let quality = sample["quality"].as_str().ok_or(400u16)?;
    if sample.as_object().ok_or(400u16)?.len() != 4
        || sample["publisher"] != m["publisher"]
        || !valid_amount(value, &m)
        || expiry(&m, stamp, &sample["quality"]).is_none()
    {
        return Err(400);
    }
    if stamp <= previous {
        return Err(409);
    }
    tx.execute(
        "UPDATE observations SET value=?,stamp=?,quality=?,version=version+1 WHERE digest=?",
        (value, stamp, quality, digest),
    )
    .map_err(|_| 503u16)?;
    crate::incidents::transition(&tx, digest, version + 1, stamp)?;
    tx.commit().map_err(|_| 503u16)?;
    let _ = crate::SAVES.send((user, source));
    Ok(json_reply(200, json!({"version":version+1})))
}

fn aggregate(values: &[i128], m: &Value) -> Option<Value> {
    let n = values.len() as i128;
    if n == 0 {
        return None;
    }
    let result = match m["statistic"].as_str()? {
        "outside-count" | "sustained-outside" => {
            let bound = |key: &str| {
                let s = m["range"][key].as_str()?;
                if !valid_amount(s, m) {
                    return None;
                }
                s.replace('.', "").parse::<i128>().ok()
            };
            let (lower, upper) = (bound("lower")?, bound("upper")?);
            if lower > upper {
                return None;
            }
            if m["statistic"] == "sustained-outside" {
                return Some(json!(
                    values.iter().all(|&v| v < lower) || values.iter().all(|&v| v > upper)
                ));
            }
            return Some(Value::String(
                values
                    .iter()
                    .filter(|&&v| v < lower || v > upper)
                    .count()
                    .to_string(),
            ));
        }
        "minimum" => *values.iter().min()?,
        "maximum" => *values.iter().max()?,
        "mean" => {
            // A full sum of 256 signed 38-digit values could overflow i128.
            let mut q = 0i128;
            let mut r = 0i128;
            for v in values {
                q = q.checked_add(v.div_euclid(n))?;
                r += v.rem_euclid(n);
            }
            q = q.checked_add(r / n)?;
            r %= n;
            q + i128::from(2 * r > n || (2 * r == n && q % 2 != 0))
        }
        _ => return None,
    };
    let scale = m["scale"].as_u64()? as usize;
    if scale > 37 {
        return None;
    }
    let mut digits = format!("{:0width$}", result.unsigned_abs(), width = scale + 1);
    if scale > 0 {
        digits.insert(digits.len() - scale, '.');
    }
    if result < 0 {
        digits.insert(0, '-');
    }
    Some(Value::String(digits))
}

fn now() -> Option<u64> {
    Some(
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .ok()?
            .as_millis() as u64,
    )
}

pub fn checked_expiry(m: &Value, reading: &Value) -> Option<u64> {
    let stamp = reading["observedAtMs"].as_u64()?;
    let mut end = expiry(m, stamp, &reading["quality"])?;
    if let Some(w) = m.get("window") {
        let first = reading["firstObservedAtMs"].as_u64()?;
        let count = reading["sampleCount"].as_u64()?;
        if first == 0
            || first > stamp
            || (first == stamp) != (count == 1)
            || count < w["minSamples"].as_u64()?
            || count > m["retention"].as_u64()?
        {
            return None;
        }
        end = end.min(first.checked_add(w["durationMs"].as_u64()?)?);
        if let Some(gap) = w.get("maxGapMs") {
            let gap = gap.as_u64()?;
            let start = now()?.saturating_sub(w["durationMs"].as_u64()?);
            if first.saturating_sub(start) > gap || stamp - first > gap.checked_mul(count - 1)? {
                return None;
            }
            end = end.min(stamp.checked_add(gap)?);
        }
    }
    (end > now()? && reading["expiresAtMs"] == end).then_some(end)
}

pub fn read(db: &Connection, user: &str, app: &str, pin: &str, b: &Value) -> Result<Value, u16> {
    let mut result = json!({"id":b["id"],"label":b["label"],"source":b["source"],"type":"quantity","measure":b["measure"],"provider":"publisher","version":0,"value":null});
    if db.table_exists(None, "observations").map_err(|_| 503u16)? {
        let input = b.get("input").unwrap_or(&b["id"]).as_str().ok_or(502u16)?;
        let row=db.query_row("SELECT version,value,stamp,quality FROM observations WHERE name=? AND workspace=? AND binding=? AND pin=? AND version>0",(user,app,input,pin),|r|Ok((r.get::<_,u64>(0)?,r.get::<_,String>(1)?,r.get::<_,u64>(2)?,r.get::<_,String>(3)?))).optional().map_err(|_|503u16)?;
        if let Some((version, value, stamp, quality)) = row {
            result["version"] = json!(version);
            if let Some(mut end) = expiry(&b["measure"], stamp, &json!(quality)) {
                let value = if b.get("input").is_some() {
                    let Some(limit @ 2..=256) = b["measure"]["retention"].as_u64() else {
                        return Err(502);
                    };
                    let mut minimum = limit;
                    let mut cutoff = 0;
                    let mut duration = 0;
                    if let Some(w) = b["measure"].get("window") {
                        duration = w["durationMs"].as_u64().ok_or(502u16)?;
                        minimum = w["minSamples"].as_u64().ok_or(502u16)?;
                        cutoff = now().ok_or(503u16)?.saturating_sub(duration);
                        if version > limit {
                            let lost=db.query_row("SELECT stamp FROM observation_boundary WHERE name=? AND workspace=? AND binding=? AND pin=?",(user,app,input,pin),|r|r.get::<_,u64>(0)).optional().map_err(|_|503u16)?;
                            if lost.is_none_or(|s| s > cutoff) {
                                if let Some(s) = lost {
                                    result["retryAtMs"] = json!(s.saturating_add(duration));
                                }
                                return Ok(result);
                            }
                        }
                    }
                    let mut stmt=db.prepare("SELECT value,stamp FROM observation_history WHERE name=? AND workspace=? AND binding=? AND pin=? ORDER BY version DESC LIMIT ?").map_err(|_|503u16)?;
                    let rows = stmt
                        .query_map((user, app, input, pin, limit), |r| {
                            Ok((r.get::<_, String>(0)?, r.get::<_, u64>(1)?))
                        })
                        .map_err(|_| 503u16)?;
                    let mut values = Vec::with_capacity(limit as usize);
                    let mut first = stamp;
                    let gap = b["measure"]["window"]["maxGapMs"].as_u64();
                    let mut retry = None;
                    for row in rows {
                        let (text, time) = row.map_err(|_| 503u16)?;
                        if time <= cutoff {
                            break;
                        }
                        if let Some(g) = gap {
                            if first.saturating_sub(time) > g && retry.is_none() {
                                // Once the left edge is close enough to the newer sample,
                                // the older half of this gap is outside the window.
                                retry = Some(first.saturating_add(duration).saturating_sub(g));
                            }
                        }
                        first = time;
                        if !valid_amount(&text, &b["measure"]) {
                            return Err(502);
                        }
                        values.push(text.replace('.', "").parse::<i128>().map_err(|_| 502u16)?);
                    }
                    if values.len() < minimum as usize {
                        return Ok(result);
                    }
                    if duration > 0 {
                        if let Some(g) = gap {
                            end = end.min(stamp.saturating_add(g));
                            if end <= now().ok_or(503u16)? {
                                return Ok(result);
                            }
                            if first.saturating_sub(cutoff) > g {
                                retry.get_or_insert(
                                    first.saturating_add(duration).saturating_sub(g),
                                );
                            }
                            if let Some(at) = retry {
                                if at < end {
                                    result["retryAtMs"] = json!(at);
                                }
                                return Ok(result);
                            }
                        }
                        end = end.min(first.saturating_add(duration));
                        result["firstObservedAtMs"] = json!(first);
                        result["sampleCount"] = json!(values.len());
                    }
                    aggregate(&values, &b["measure"]).ok_or(502u16)?
                } else {
                    Value::String(value)
                };
                result["value"] = value;
                result["quality"] = json!(quality);
                result["observedAtMs"] = json!(stamp);
                result["expiresAtMs"] = json!(end);
            }
        }
    }
    Ok(result)
}
