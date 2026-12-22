use crate::dispatch_remote::Remote;
use serde_json::json;
use std::path::Path;

pub fn run(args: &[String]) -> Result<(), String> {
    let pin = args.first().ok_or("missing pin")?;
    let mut capacity = None;
    let mut minimum = 1u64;
    let mut prefer_loopback = false;
    let mut candidates = Vec::new();
    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--capacity" | "--minimum" => {
                let flag = args[i].as_str();
                i += 1;
                let value = args
                    .get(i)
                    .ok_or("missing provider budget")?
                    .parse::<u64>()
                    .map_err(|_| "invalid provider budget")?;
                if flag == "--capacity" {
                    capacity = Some(value);
                } else {
                    minimum = value;
                }
            }
            "--prefer-loopback" => prefer_loopback = true,
            path => candidates.push(path.to_owned()),
        }
        i += 1;
    }
    let capacity = capacity.ok_or("missing capacity")?;
    if !(1..=8).contains(&candidates.len()) || !(1..=capacity).contains(&minimum) || capacity > 1024
    {
        return Err("invalid provider budget".into());
    }

    let mut best: Option<((bool, u64), usize, String)> = None;
    for (index, path) in candidates.iter().enumerate() {
        let Ok(remote) = Remote::open(Path::new(path), "remote-ledger", pin, capacity) else {
            continue;
        };
        let Some(remaining) = remote.remaining else {
            continue;
        };
        if remaining < minimum {
            continue;
        }
        let score = (prefer_loopback && remote.is_loopback(), remaining);
        if best.as_ref().is_none_or(|current| score > current.0) {
            best = Some((score, index, remote.installation));
        }
    }
    let ((_, remaining), index, installation) =
        best.ok_or("no compatible provider with sufficient capacity")?;
    println!(
        "{}",
        json!({"path": candidates[index], "installation": installation, "remaining": remaining})
    );
    Ok(())
}
