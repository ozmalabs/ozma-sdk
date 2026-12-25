use serde_json::{Map, Value};
use std::collections::HashSet;

const SCHEMA: &str = "org.ozma.temporal/1";

#[derive(Clone, Debug)]
struct Track {
    target: String,
    property: String,
    from: f64,
    to: f64,
}

#[derive(Clone, Debug)]
pub struct Timeline {
    duration: u64,
    smooth: bool,
    tracks: Vec<Track>,
}

fn exact_keys(value: &Value, expected: &[&str]) -> bool {
    value
        .as_object()
        .is_some_and(|o| o.len() == expected.len() && expected.iter().all(|k| o.contains_key(*k)))
}

fn number(value: &Value, name: &str) -> Result<f64, String> {
    value
        .as_number()
        .and_then(|n| n.as_f64())
        .filter(|n| n.is_finite())
        .ok_or_else(|| format!("{name} must be a finite number"))
}

impl Timeline {
    pub fn validate(spec: &Value, targets: Option<&[String]>) -> Result<Self, String> {
        if !exact_keys(spec, &["schema", "durationMs", "easing", "tracks"]) {
            return Err("timeline must have exactly schema, durationMs, easing, and tracks".into());
        }
        if spec["schema"].as_str() != Some(SCHEMA) {
            return Err("unsupported timeline schema".into());
        }
        let duration = spec["durationMs"]
            .as_u64()
            .filter(|n| (1..=60000).contains(n))
            .ok_or("durationMs must be an integer from 1 to 60000")?;
        let smooth = match spec["easing"].as_str() {
            Some("linear") => false,
            Some("smoothstep") => true,
            _ => return Err("unsupported easing".into()),
        };
        let tracks = spec["tracks"]
            .as_array()
            .filter(|a| (1..=256).contains(&a.len()))
            .ok_or("tracks must contain 1 to 256 entries")?;
        let mut seen = HashSet::new();
        let mut canonical = Vec::with_capacity(tracks.len());
        for t in tracks {
            if !exact_keys(t, &["target", "property", "from", "to"]) {
                return Err("each track must have exactly target, property, from, and to".into());
            }
            let target = t["target"].as_str().ok_or("invalid target id")?;
            let valid_target = !target.is_empty()
                && target.len() <= 64
                && target.as_bytes()[0].is_ascii_alphabetic()
                && target
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b));
            if !valid_target {
                return Err("invalid target id".into());
            }
            let property = t["property"].as_str().ok_or("unsupported property")?;
            let (lo, hi) = match property {
                "x" | "y" => (-1e6, 1e6),
                "rotation" => (-36000.0, 36000.0),
                "opacity" => (0.0, 1.0),
                "scale" => (0.01, 100.0),
                _ => return Err("unsupported property".into()),
            };
            if let Some(allowed) = targets {
                if !allowed.iter().any(|v| v == target) {
                    return Err("target is not allowed".into());
                }
            }
            if !seen.insert((target.to_owned(), property.to_owned())) {
                return Err("duplicate target/property track".into());
            }
            let from = number(&t["from"], "from")?;
            let to = number(&t["to"], "to")?;
            if !(lo..=hi).contains(&from) || !(lo..=hi).contains(&to) {
                return Err(format!("{property} values out of range"));
            }
            canonical.push(Track {
                target: target.into(),
                property: property.into(),
                from,
                to,
            });
        }
        Ok(Self {
            duration,
            smooth,
            tracks: canonical,
        })
    }

    pub fn sample(&self, elapsed_ms: f64, reduced_motion: bool) -> Result<Value, String> {
        if !elapsed_ms.is_finite() {
            return Err("elapsed_ms must be a finite number".into());
        }
        let mut p = if reduced_motion {
            1.0
        } else {
            (elapsed_ms / self.duration as f64).clamp(0.0, 1.0)
        };
        if self.smooth {
            p = p * p * (3.0 - 2.0 * p);
        }
        let mut result = Map::new();
        for t in &self.tracks {
            let value = if p == 1.0 {
                t.to
            } else {
                t.from + (t.to - t.from) * p
            };
            let object = result
                .entry(t.target.clone())
                .or_insert_with(|| Value::Object(Map::new()))
                .as_object_mut()
                .unwrap();
            object.insert(t.property.clone(), Value::from(value));
        }
        Ok(Value::Object(result))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn spec(easing: &str) -> Value {
        serde_json::json!({"schema":SCHEMA,"durationMs":100,"easing":easing,"tracks":[{"target":"box","property":"x","from":0,"to":10}]})
    }
    #[test]
    fn linear_and_clamps() {
        let t = Timeline::validate(&spec("linear"), None).unwrap();
        assert_eq!(t.sample(50.0, false).unwrap()["box"]["x"], 5.0);
        assert_eq!(t.sample(-1.0, false).unwrap()["box"]["x"], 0.0);
    }
    #[test]
    fn smooth_and_reduced_motion() {
        let t = Timeline::validate(&spec("smoothstep"), None).unwrap();
        assert_eq!(t.sample(25.0, false).unwrap()["box"]["x"], 1.5625);
        assert_eq!(t.sample(-20.0, true).unwrap()["box"]["x"], 10.0);
    }
    #[test]
    fn rejects_duplicates_and_bad_specs() {
        let mut v = spec("linear");
        let duplicate = v["tracks"][0].clone();
        v["tracks"].as_array_mut().unwrap().push(duplicate);
        assert!(Timeline::validate(&v, None).is_err());
    }
}
