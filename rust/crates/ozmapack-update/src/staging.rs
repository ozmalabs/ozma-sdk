//! Local staging receipts are never boot or activation authorization.
use super::{
    repository::{self, Offer},
    verify, Release, LIMIT,
};
use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    path::Path,
};

pub(super) fn reserve(dest: &Path, r: &Release, bytes: &[u8]) -> Result<[File; 2]> {
    let needed = r
        .boot
        .length
        .checked_add(r.core.length)
        .and_then(|n| n.checked_add(bytes.len() as u64))
        .context("capacity overflow")?;
    ensure!(
        fs2::available_space(dest)? >= needed,
        "insufficient staging capacity"
    );
    let allocate = |name: &str, len: u64| -> Result<File> {
        let file = File::create_new(dest.join(name))?;
        fs2::FileExt::allocate(&file, len).context("cannot reserve projection space")?;
        Ok(file)
    };
    let boot = allocate("boot", r.boot.length)?;
    let core = allocate("core", r.core.length)?;
    repository::publish(dest, "pending.json", bytes)?;
    File::open(
        dest.canonicalize()?
            .parent()
            .context("invalid staging parent")?,
    )?
    .sync_all()?;
    Ok([boot, core])
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Receipt {
    descriptor_sha256: String,
    reused_bytes: usize,
    published: bool,
}

fn receipt_name(dest: &Path) -> Result<String> {
    let path = dest.canonicalize()?;
    Ok(format!(
        "stage-{}.json",
        hex::encode(Sha256::digest(path.as_os_str().as_encoded_bytes()))
    ))
}

pub(super) fn finish(state: &Path, dest: &Path, bytes: &[u8], reused: usize) -> Result<()> {
    let name = receipt_name(dest)?;
    let receipt = Receipt {
        descriptor_sha256: hex::encode(Sha256::digest(bytes)),
        reused_bytes: reused,
        published: false,
    };
    repository::publish(state, &name, &serde_json::to_vec(&receipt)?)?;
    publish(state, dest, &name, receipt)
}

fn publish(state: &Path, dest: &Path, name: &str, mut receipt: Receipt) -> Result<()> {
    let pending = dest.join("pending.json");
    let final_path = dest.join("core.json");
    if pending.try_exists()? {
        ensure!(
            !final_path.try_exists()? && !receipt.published,
            "conflicting publication"
        );
        fs::rename(pending, final_path)?;
    }
    File::open(dest)?.sync_all()?;
    receipt.published = true;
    repository::publish(state, name, &serde_json::to_vec(&receipt)?)
}

/// Reconcile a verified staging operation after interruption or a lost reply.
/// The caller retains exclusive ownership of the staging path. No metadata
/// refresh is performed; activation must independently recheck host policy.
pub fn recover_staging(state: &Path, dest: &Path) -> Result<usize> {
    let _lock = repository::lock(state)?;
    let name = receipt_name(dest)?;
    let receipt: Receipt = serde_json::from_slice(&fs::read(state.join(&name))?)?;
    let pending = dest.join("pending.json");
    let path = if pending.try_exists()? {
        pending
    } else {
        dest.join("core.json")
    };
    ensure!(
        path.metadata()?.len() <= LIMIT as u64,
        "descriptor too large"
    );
    let bytes = fs::read(path)?;
    ensure!(
        hex::encode(Sha256::digest(&bytes)) == receipt.descriptor_sha256,
        "changed descriptor"
    );
    let release = verify(dest, &bytes)?;
    ensure!(
        Offer::new(&release, &bytes).current(state)?,
        "superseded stage"
    );
    let reused = receipt.reused_bytes;
    publish(state, dest, &name, receipt)?;
    Ok(reused)
}
