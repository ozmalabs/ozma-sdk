//! Validation for local spreadsheet money and quantity bindings.
use serde_json::Value;
use std::collections::BTreeSet;

fn exact_keys(v: &Value, keys: &[&str]) -> bool {
    v.as_object()
        .is_some_and(|o| o.len() == keys.len() && keys.iter().all(|k| o.contains_key(*k)))
}
fn integer(v: &Value, low: i64, high: i64) -> bool {
    v.as_i64().is_some_and(|n| (low..=high).contains(&n))
}
fn name(s: &str) -> bool {
    (1..=96).contains(&s.len())
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_.-".contains(&c))
}
fn policy(v: &Value) -> bool {
    exact_keys(v, &["maxAgeMs", "quality"])
        && integer(&v["maxAgeMs"], 1000, 86400000)
        && matches!(v["quality"].as_str(), Some("good" | "verified"))
}
pub(crate) fn quantity(m: &Value) -> bool {
    let Some(o) = m.as_object() else { return false };
    let provenance = m["provenance"].as_str();
    let base = [
        "schema",
        "quantity",
        "unit",
        "scope",
        "precision",
        "scale",
        "signed",
        "freshness",
        "provenance",
    ];
    let mut expected: BTreeSet<&str> = base.into_iter().collect();
    if provenance == Some("publisher") {
        expected.extend(["publisher", "retention"]);
        if o.contains_key("statistic") {
            expected.insert("statistic");
        }
        if matches!(
            m["statistic"].as_str(),
            Some("outside-count" | "sustained-outside")
        ) {
            expected.insert("range");
        }
        if o.contains_key("window") {
            expected.insert("window");
        }
    }
    if o.keys().map(String::as_str).collect::<BTreeSet<_>>() != expected {
        return false;
    }
    if m["schema"] != "org.ozma.data.quantity/1"
        || !(m["freshness"] == "current" || policy(&m["freshness"]))
        || !matches!(provenance, Some("committed-cell" | "publisher"))
        || !m["signed"].is_boolean()
        || !integer(&m["precision"], 1, 38)
        || !integer(&m["scale"], 0, m["precision"].as_i64().unwrap_or(0) - 1)
        || !m["quantity"]
            .as_str()
            .and_then(|s| s.split_once('/'))
            .is_some_and(|(k, v)| {
                name(k)
                    && (1..=6).contains(&v.len())
                    && !v.starts_with('0')
                    && v.bytes().all(|b| b.is_ascii_digit())
            })
        || !m["unit"].as_str().is_some_and(|s| {
            (1..=32).contains(&s.len())
                && (s.as_bytes()[0].is_ascii_alphanumeric() || s.starts_with('%'))
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"%./_-".contains(&b))
        })
        || !m["scope"].as_str().is_some_and(name)
    {
        return false;
    }
    if provenance == Some("committed-cell") {
        return !o.contains_key("publisher");
    }
    if !policy(&m["freshness"])
        || !m["publisher"].as_str().is_some_and(name)
        || o.get("statistic").is_some_and(|s| !s.is_string())
    {
        return false;
    }
    let latest = m["retention"] == "latest" && !o.contains_key("statistic");
    let retained = integer(&m["retention"], 2, 256)
        && matches!(
            m["statistic"].as_str().unwrap_or("mean"),
            "minimum" | "maximum" | "mean" | "outside-count" | "sustained-outside"
        )
        && (m["statistic"] != "sustained-outside" || o.contains_key("window"));
    if !(latest || retained) {
        return false;
    }
    if o.contains_key("range") {
        let decimal = |k: &str| {
            m["range"][k]
                .as_str()
                .filter(|s| crate::api::valid_amount(s, m))
                .and_then(|s| s.replace('.', "").parse::<i128>().ok())
        };
        if !exact_keys(&m["range"], &["lower", "upper"])
            || !matches!((decimal("lower"),decimal("upper")),(Some(a),Some(b)) if a<=b)
        {
            return false;
        }
    }
    if o.contains_key("window") {
        let w = &m["window"];
        if !o.contains_key("statistic")
            || !(exact_keys(w, &["durationMs", "minSamples"])
                || exact_keys(w, &["durationMs", "minSamples", "maxGapMs"]))
            || !integer(&w["durationMs"], 1000, 86400000)
            || !integer(&w["minSamples"], 1, m["retention"].as_i64().unwrap_or(0))
            || (w.get("maxGapMs").is_some()
                && !integer(&w["maxGapMs"], 1, w["durationMs"].as_i64().unwrap_or(0)))
            || (m["statistic"] == "sustained-outside"
                && (!integer(&w["minSamples"], 2, 256) || w.get("maxGapMs").is_none()))
        {
            return false;
        }
    }
    true
}
fn budget(m: &Value) -> bool {
    exact_keys(
        m,
        &[
            "schema",
            "currency",
            "scale",
            "period",
            "scope",
            "freshness",
        ],
    ) && m["schema"] == "org.ozma.approved-budget/1"
        && m["freshness"] == "current"
        && integer(&m["scale"], 0, 4)
        && m["currency"]
            .as_str()
            .is_some_and(|s| s.len() == 3 && s.bytes().all(|b| b.is_ascii_uppercase()))
        && m["period"].as_str().is_some_and(|s| {
            matches!(
                s.as_bytes(),
                [
                    b'1'..=b'9',
                    b'0'..=b'9',
                    b'0'..=b'9',
                    b'0'..=b'9',
                    b'-',
                    b'Q',
                    b'1'..=b'4'
                ]
            )
        })
        && m["scope"].as_str().is_some_and(name)
}
fn timed(m: &Value) -> bool {
    m["freshness"].is_object()
}

/// Validate a local spreadsheet money or quantity binding. Caller validates the common fields.
pub fn validate(binding: &Value) -> Result<(), String> {
    let kind = binding["type"].as_str().unwrap_or("");
    let measure = &binding["measure"];
    if binding.get("incident").is_some()
        || !matches!(kind, "money" | "quantity")
        || !(if kind == "money" {
            budget(measure)
        } else {
            quantity(measure)
        })
    {
        return Err("invalid decimal measurement contract".into());
    }
    let timed = kind == "quantity" && timed(measure);
    if binding["document"] != "primary"
        || !integer(&binding["row"], 1, 500)
        || !integer(&binding["column"], 1, 100)
    {
        return Err("invalid cell binding".into());
    }
    if timed {
        let tc = &binding["timestampColumn"];
        let qc = &binding["qualityColumn"];
        if !integer(tc, 1, 100)
            || !integer(qc, 1, 100)
            || tc == &binding["column"]
            || qc == &binding["column"]
            || tc == qc
        {
            return Err("expected distinct observation columns".into());
        }
        if binding.as_object().is_none_or(|o| o.len() != 12) {
            return Err("invalid cell binding".into());
        }
    } else if binding.as_object().is_none_or(|o| o.len() != 10) {
        return Err("invalid cell binding".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn budget_exact_shape() {
        let m = serde_json::json!({"schema":"org.ozma.approved-budget/1","currency":"USD","scale":2,"period":"2025-Q1","scope":"ops","freshness":"current"});
        assert!(budget(&m));
        assert!(!budget(
            &serde_json::json!({"schema":"org.ozma.approved-budget/1","currency":"USD","scale":2,"period":"2025-Q1","scope":"ops","freshness":"current","x":1})
        ));
    }
    #[test]
    fn timed_columns_must_be_distinct() {
        let mut b = serde_json::json!({"id":"air","label":"Air","access":"read","source":"log","targets":["overview"],"type":"quantity","measure":{"schema":"org.ozma.data.quantity/1","quantity":"room.temp/1","unit":"Cel","scope":"ops","precision":5,"scale":2,"signed":true,"provenance":"committed-cell","freshness":{"maxAgeMs":60000,"quality":"good"}},"document":"primary","row":1,"column":2,"timestampColumn":3,"qualityColumn":4});
        assert!(validate(&b).is_ok());
        b["qualityColumn"] = serde_json::json!(3);
        assert!(validate(&b).is_err());
    }
}
