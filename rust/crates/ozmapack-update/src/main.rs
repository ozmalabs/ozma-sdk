use anyhow::{bail, Result};
use std::path::Path;

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.first().is_some_and(|a| a == "runtime") && args.len() >= 5 {
        let (repo, root, state, minimum) = (&args[1], &args[2], &args[3], &args[4]);
        let mut profile = None;
        let mut arch = None;
        let mut i = 5;
        while i < args.len() {
            anyhow::ensure!(i + 1 < args.len(), "runtime option requires a value");
            match args[i].as_str() {
                "--profile" => {
                    anyhow::ensure!(profile.is_none(), "duplicate --profile");
                    profile = Some(args[i + 1].as_str());
                }
                "--arch" => {
                    anyhow::ensure!(arch.is_none(), "duplicate --arch");
                    arch = Some(args[i + 1].as_str());
                }
                _ => bail!("unknown runtime option {}", args[i]),
            }
            i += 2;
        }
        let bundle = ozmapack_update::fetch_runtime_offline_for(
            Path::new(repo),
            &std::fs::read(root)?,
            Path::new(state),
            minimum,
            profile,
            arch,
        )?;
        println!(
            "{}",
            serde_json::to_string(
                &serde_json::json!({"version":bundle.version,"target":bundle.target,"path":bundle.path,"sha256":bundle.sha256,"length":bundle.length})
            )?
        );
        return Ok(());
    }
    if let [command, state, dest] = args.as_slice() {
        if command == "recover" {
            let reused = ozmapack_update::recover_staging(Path::new(state), Path::new(dest))?;
            println!("reconciled staging only; reused_bytes={reused}");
            return Ok(());
        }
    }
    let [repo, root, state, dest, target, minimum, rest @ ..] = args.as_slice() else {
        bail!("REPO ROOT STATE NEW_DIR TARGET MIN_SEQUENCE [BASE]")
    };
    anyhow::ensure!(rest.len() <= 1, "too many arguments");
    let reused = ozmapack_update::stage_offline(
        Path::new(repo),
        &std::fs::read(root)?,
        Path::new(state),
        Path::new(dest),
        rest.first().map(Path::new),
        target,
        minimum.parse()?,
    )?;
    println!("verified staging only; reused_bytes={reused}");
    Ok(())
}
