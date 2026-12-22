use anyhow::{Result, bail};
use std::path::Path;

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if let [command, repo, root, state, minimum] = args.as_slice() {
        if command == "runtime" {
            let bundle = ozmapack_update::fetch_runtime_offline(
                Path::new(repo),
                &std::fs::read(root)?,
                Path::new(state),
                minimum,
            )?;
            println!(
                "{}",
                serde_json::to_string(&serde_json::json!({
                    "version": bundle.version, "target": bundle.target,
                    "path": bundle.path, "sha256": bundle.sha256, "length": bundle.length
                }))?
            );
            return Ok(());
        }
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
