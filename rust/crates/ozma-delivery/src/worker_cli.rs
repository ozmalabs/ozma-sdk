use std::{
    io::{BufRead, Read},
    path::Path,
};

/// Run a worker command. `args` starts immediately after the `maintenance`
/// subcommand.
pub fn run(args: &[String]) -> Result<(), String> {
    let mut root: Option<&str> = None;
    let mut principal: Option<&str> = None;
    let mut workspace: Option<&str> = None;
    let mut binding: Option<&str> = None;
    let mut index = 0;

    while index < args.len() {
        let slot = match args[index].as_str() {
            "--root" => &mut root,
            "--principal" => &mut principal,
            "--workspace" => &mut workspace,
            "--binding" => &mut binding,
            _ => break,
        };
        if slot.is_some() {
            return Err(format!("repeated option: {}", args[index]));
        }
        let value = args
            .get(index + 1)
            .ok_or_else(|| format!("missing value for {}", args[index]))?;
        if value.starts_with("--") || value.is_empty() {
            return Err(format!("invalid value for {}", args[index]));
        }
        *slot = Some(value);
        index += 2;
    }

    let root = root.ok_or_else(|| "missing --root".to_owned())?;
    let principal = principal.ok_or_else(|| "missing --principal".to_owned())?;
    let workspace = workspace.ok_or_else(|| "missing --workspace".to_owned())?;
    let binding = binding.ok_or_else(|| "missing --binding".to_owned())?;
    let rest = &args[index..];
    let command = rest
        .first()
        .ok_or_else(|| "missing worker command".to_owned())?
        .as_str();

    let (target, needs_token) = match command {
        "jobs" | "claim" if rest.len() == 1 => (None, false),
        "finish" | "resolve" if rest.len() == 4 => {
            let id = rest[2]
                .parse::<u64>()
                .map_err(|_| "invalid job ID".to_owned())?;
            if id == 0 || id > i64::MAX as u64 {
                return Err("invalid job ID".into());
            }
            let outcome = rest[3].as_str();
            if !matches!(outcome, "completed" | "retry" | "failed") {
                return Err("invalid finish outcome".into());
            }
            (Some((rest[1].as_str(), id, outcome)), command == "finish")
        }
        "jobs" | "claim" | "finish" | "resolve" => return Err("malformed worker command".into()),
        _ => return Err("unknown worker command".into()),
    };

    let mut token = None;
    if needs_token {
        let mut bytes = Vec::new();
        std::io::stdin()
            .lock()
            .take(129)
            .read_until(b'\n', &mut bytes)
            .map_err(|e| format!("failed to read token: {e}"))?;
        if bytes.len() > 128 {
            return Err("token exceeds 128 bytes".into());
        }
        while bytes.last().is_some_and(|b| b.is_ascii_whitespace()) {
            bytes.pop();
        }
        if bytes.first().is_some_and(|b| b.is_ascii_whitespace()) || bytes.is_empty() {
            return Err("invalid token".into());
        }
        token = Some(String::from_utf8(bytes).map_err(|_| "token is not UTF-8".to_owned())?);
    }

    let result = crate::worker::execute(
        Path::new(root),
        [principal, workspace, binding],
        command,
        target,
        token.as_deref(),
    )?;
    println!(
        "{}",
        serde_json::to_string(&result).map_err(|e| e.to_string())?
    );
    Ok(())
}
