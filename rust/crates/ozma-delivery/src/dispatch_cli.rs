use std::path::Path;

/// Run a local maintenance dispatch command. `args` starts after `dispatch`.
pub fn run(args: &[String]) -> Result<(), String> {
    let command = args
        .first()
        .ok_or_else(|| "missing dispatch command".to_owned())?;
    let due = match command.as_str() {
        "run" => false,
        "due" => true,
        _ => return Err("unknown dispatch command".into()),
    };

    let root = args.get(1).ok_or_else(|| "missing root".to_owned())?;
    if root.is_empty() || root.starts_with("--") {
        return Err("invalid root".into());
    }
    let mut principal = None;
    let mut workspace = None;
    let mut binding = None;
    let mut ledger = None;
    let mut kind = "local-ledger";
    let mut cpu: Option<u64> = None;
    let mut memory: Option<u64> = None;
    let mut file: Option<u64> = None;

    let mut i = 2;
    while i < args.len() {
        let option = args[i].as_str();
        let value = args
            .get(i + 1)
            .ok_or_else(|| format!("missing value for {option}"))?;
        if value.is_empty() || value.starts_with("--") {
            return Err(format!("invalid value for {option}"));
        }
        macro_rules! set_text {
            ($slot:expr) => {{
                if $slot.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                $slot = Some(value.as_str());
            }};
        }
        match option {
            "--principal" => set_text!(principal),
            "--workspace" => set_text!(workspace),
            "--binding" => set_text!(binding),
            "--ledger" => set_text!(ledger),
            "--remote" => {
                set_text!(ledger);
                kind = "remote-ledger";
            }
            "--ozagia" => {
                set_text!(ledger);
                kind = "ozagia-console";
            }
            "--cpu-seconds" => {
                if cpu.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                cpu = Some(
                    value
                        .parse()
                        .map_err(|_| "invalid --cpu-seconds".to_owned())?,
                );
            }
            "--memory-mib" => {
                if memory.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                memory = Some(
                    value
                        .parse()
                        .map_err(|_| "invalid --memory-mib".to_owned())?,
                );
            }
            "--file-mib" => {
                if file.is_some() {
                    return Err(format!("repeated option: {option}"));
                }
                file = Some(value.parse().map_err(|_| "invalid --file-mib".to_owned())?);
            }
            _ => return Err(format!("unknown option: {option}")),
        }
        i += 2;
    }

    let principal = principal.ok_or_else(|| "missing --principal".to_owned())?;
    let workspace = workspace.ok_or_else(|| "missing --workspace".to_owned())?;
    let binding = binding.ok_or_else(|| "missing --binding".to_owned())?;
    let ledger = ledger.ok_or_else(|| "missing --ledger".to_owned())?;
    let cpu = cpu.unwrap_or(10);
    let memory = memory.unwrap_or(256);
    let file = file.unwrap_or(64);
    if !(1..=300).contains(&cpu) || !(64..=4096).contains(&memory) || !(4..=4096).contains(&file) {
        return Err("invalid operator resource limits".into());
    }

    lower_limit(libc::RLIMIT_CPU as _, cpu)?;
    lower_limit(
        libc::RLIMIT_AS as _,
        memory.checked_mul(1 << 20).ok_or("memory limit overflow")?,
    )?;
    lower_limit(
        libc::RLIMIT_FSIZE as _,
        file.checked_mul(1 << 20).ok_or("file limit overflow")?,
    )?;

    let result = crate::dispatch::execute(
        Path::new(root),
        [principal, workspace, binding],
        Path::new(ledger),
        kind,
        due,
    )?;
    println!(
        "{}",
        serde_json::to_string(&result).map_err(|e| e.to_string())?
    );
    Ok(())
}

fn lower_limit(resource: u32, requested: u64) -> Result<(), String> {
    // SAFETY: getrlimit/setrlimit receive valid pointers to initialized rlimit structs.
    unsafe {
        let mut limits = std::mem::MaybeUninit::<libc::rlimit>::uninit();
        if libc::getrlimit(resource as _, limits.as_mut_ptr()) != 0 {
            return Err(format!(
                "getrlimit failed: {}",
                std::io::Error::last_os_error()
            ));
        }
        let mut limits = limits.assume_init();
        let target =
            libc::rlim_t::try_from(requested).map_err(|_| "limit unsupported on this platform")?;
        if limits.rlim_cur == libc::RLIM_INFINITY || target < limits.rlim_cur {
            limits.rlim_cur = target;
            if libc::setrlimit(resource as _, &limits) != 0 {
                return Err(format!(
                    "setrlimit failed: {}",
                    std::io::Error::last_os_error()
                ));
            }
        }
    }
    Ok(())
}
