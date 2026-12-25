use ozma_delivery::temporal;

use serde_json::Value;
use std::io::{self, Read};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    const MAX_INPUT: usize = 1024 * 1024;
    let mut input = Vec::new();
    io::stdin()
        .take((MAX_INPUT + 1) as u64)
        .read_to_end(&mut input)?;
    if input.len() > MAX_INPUT {
        return Err("input exceeds 1 MiB".into());
    }
    let request: Value = serde_json::from_slice(&input)?;
    let object = request.as_object().ok_or("request must be an object")?;
    if object
        .keys()
        .any(|k| k != "spec" && k != "times" && k != "reducedMotion")
        || !object.contains_key("spec")
        || !object.contains_key("times")
    {
        return Err("request must contain spec and times (optional reducedMotion)".into());
    }
    let reduced = request
        .get("reducedMotion")
        .map(Value::as_bool)
        .unwrap_or(Some(false))
        .ok_or("reducedMotion must be boolean")?;
    let times = request["times"]
        .as_array()
        .filter(|a| a.len() <= 4096)
        .ok_or("times must be an array of at most 4096 values")?;
    let timeline = temporal::Timeline::validate(&request["spec"], None)?;
    let states = times
        .iter()
        .map(|time| {
            let elapsed = time.as_f64().ok_or("each time must be a finite number")?;
            timeline.sample(elapsed, reduced).map_err(|e| e.into())
        })
        .collect::<Result<Vec<_>, Box<dyn std::error::Error>>>()?;
    println!("{}", serde_json::to_string(&states)?);
    Ok(())
}
