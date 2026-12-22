//! Offline Core release verification.
#![forbid(unsafe_code)]

use anyhow::{ensure, Context, Result};
use futures_util::TryStreamExt;
use ozmapack_boot::{readonly::Image, Device, Error};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};
use tough::{Repository, TargetName};
use url::Url;
mod repository;
mod runtime_bundle;
mod staging;
pub use runtime_bundle::fetch_runtime_bundle_for;
pub use runtime_bundle::{fetch_runtime_bundle, RuntimeBundle};
pub use staging::recover_staging;

/// Fetch a signed Runtime bundle from an offline TUF repository using the updater's trusted state.
pub fn fetch_runtime_offline(
    repository_path: &Path,
    root: &[u8],
    state: &Path,
    minimum: &str,
) -> Result<RuntimeBundle> {
    fetch_runtime_offline_for(repository_path, root, state, minimum, None, None)
}

pub fn fetch_runtime_offline_for(
    repository_path: &Path,
    root: &[u8],
    state: &Path,
    minimum: &str,
    profile: Option<&str>,
    arch: Option<&str>,
) -> Result<RuntimeBundle> {
    ensure!(
        tokio::runtime::Handle::try_current().is_err(),
        "requires a dedicated worker"
    );
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?
        .block_on(async {
            std::fs::create_dir_all(state)?;
            let _lock = repository::lock(state)?;
            let url = Url::from_directory_path(repository_path.canonicalize()?)
                .map_err(|_| anyhow::anyhow!("bad repository"))?;
            let repo = repository::load(root, state, url).await?;
            fetch_runtime_bundle_for(&repo, &state.join("runtime-cache"), minimum, profile, arch)
                .await
        })
}

const BLOCK: usize = 65536;
const LIMIT: usize = 8 << 20;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Release {
    pub schema: String,
    pub target: String,
    pub generation: String,
    pub sequence: u64,
    pub rollback_index: u64,
    boot: Artifact,
    core: Artifact,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Artifact {
    length: u64,
    sha256: String,
    pin: String,
    blocks: Vec<String>,
}

fn digest(s: &str) -> Result<[u8; 32]> {
    let mut bytes = [0; 32];
    hex::decode_to_slice(s, &mut bytes)?;
    ensure!(hex::encode(bytes) == s, "noncanonical digest");
    Ok(bytes)
}

pub fn parse(bytes: &[u8]) -> Result<Release> {
    ensure!(bytes.len() <= LIMIT, "descriptor too large");
    let r: Release = serde_json::from_slice(bytes)?;
    ensure!(
        r.schema == "org.ozma.core-pack/1"
            && r.sequence > 0
            && r.rollback_index > 0
            && !r.target.is_empty(),
        "invalid release"
    );
    digest(&r.generation)?;
    for a in [&r.boot, &r.core] {
        ensure!(
            a.length > 0 && a.length.div_ceil(BLOCK as u64) == a.blocks.len() as u64,
            "bad extent count"
        );
        digest(&a.pin)?;
        digest(&a.sha256)?;
        for h in &a.blocks {
            digest(h)?;
        }
    }
    Ok(r)
}

struct Disk(File);
impl Device for Disk {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error> {
        let mut f = &self.0;
        f.seek(SeekFrom::Start(offset))
            .and_then(|_| f.read_exact(out))
            .map_err(|_| Error::Read)
    }
}

fn checked(path: &Path, a: &Artifact) -> Result<Disk> {
    let mut f = File::open(path)?;
    ensure!(f.metadata()?.len() == a.length, "length mismatch");
    let mut hash = Sha256::new();
    std::io::copy(&mut f, &mut hash)?;
    ensure!(
        hex::encode(hash.finalize()) == a.sha256,
        "readback mismatch"
    );
    Ok(Disk(f))
}

/// Caller supplies an immutable directory and independently authenticated descriptor.
pub fn verify(dir: &Path, bytes: &[u8]) -> Result<Release> {
    let r = parse(bytes)?;
    let boot = checked(&dir.join("boot"), &r.boot)?;
    let core = checked(&dir.join("core"), &r.core)?;
    let generation = digest(&r.generation)?;
    let mut page = [0; 4096];
    boot.read_exact(0, &mut page).ok().context("boot header")?;
    ensure!(page[24..56] == generation, "mixed boot generation");
    let uki = ozmapack_boot::lookup(&boot, digest(&r.boot.pin)?, "uki")
        .ok()
        .context("missing UKI")?;
    ensure!(uki.size > 0, "empty UKI");
    uki.verify(&boot).ok().context("invalid UKI bytes")?;
    let image = Image::open(&core, digest(&r.core.pin)?, &mut page)
        .ok()
        .context("core header")?;
    ensure!(image.head() == generation, "mixed core generation");
    let init = image
        .resolve("init", "native", None, &mut page)
        .ok()
        .context("missing init")?;
    ensure!(
        init.size() > 0 && init.size() <= r.core.length.saturating_mul(128),
        "invalid init length"
    );
    let mut scratch = vec![0; BLOCK];
    let mut output = vec![0; BLOCK];
    for i in 0..init.size().div_ceil(image.block_size() as u64) {
        image
            .read_block(&init, i, &mut page, &mut scratch, &mut output)
            .ok()
            .context("invalid init block")?;
    }
    Ok(r)
}

async fn fetch(repo: &Repository, name: &str, max: usize) -> Result<Vec<u8>> {
    let name = TargetName::new(name)?;
    let delegated = repo.targets().signed.delegated_targets("core")?;
    let authorized = delegated
        .signed
        .targets
        .get(&name)
        .context("outside Core delegation")?;
    let selected = repo.targets().signed.find_target(&name, false)?;
    ensure!(
        authorized.length == selected.length
            && authorized.hashes.sha256 == selected.hashes.sha256
            && selected.length <= max as u64,
        "Core target mismatch"
    );
    let stream = repo.read_target(&name).await?.context("missing target")?;
    futures_util::pin_mut!(stream);
    let mut out = Vec::new();
    while let Some(chunk) = stream.try_next().await? {
        ensure!(chunk.len() <= max - out.len(), "oversized target");
        out.extend_from_slice(&chunk);
    }
    Ok(out)
}

/// Offline fixture provider. The caller owns the staging parent exclusively.
/// No activation, slot selection or platform signature approval occurs here.
/// Blocking entry point for a dedicated update worker outside an async runtime.
pub fn stage_offline(
    repository: &Path,
    root: &[u8],
    state: &Path,
    dest: &Path,
    base: Option<&Path>,
    target: &str,
    minimum: u64,
) -> Result<usize> {
    ensure!(
        tokio::runtime::Handle::try_current().is_err(),
        "requires a dedicated worker"
    );
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?
        .block_on(stage(repository, root, state, dest, base, target, minimum))
}

async fn stage(
    repository: &Path,
    root: &[u8],
    state: &Path,
    dest: &Path,
    base: Option<&Path>,
    target: &str,
    minimum: u64,
) -> Result<usize> {
    let url = Url::from_directory_path(repository.canonicalize()?)
        .map_err(|_| anyhow::anyhow!("bad repository"))?;
    let _lock = repository::lock(state)?;
    let repo = repository::load(root, state, url).await?;
    let bytes = fetch(&repo, "core.json", LIMIT).await?;
    let r = parse(&bytes)?;
    ensure!(
        r.target == target && r.sequence > minimum,
        "target or sequence denied"
    );
    let offer = repository::Offer::new(&r, &bytes);
    offer.check(state)?;
    std::fs::create_dir(dest)?;
    let [boot, core] = staging::reserve(dest, &r, &bytes)?;
    let mut reused = 0;
    for (name, a, mut file) in [("boot", &r.boot, boot), ("core", &r.core, core)] {
        let mut prior = base.and_then(|b| File::open(b.join(name)).ok());
        for (i, h) in a.blocks.iter().enumerate() {
            let offset = (i * BLOCK) as u64;
            let n = (a.length - offset).min(BLOCK as u64) as usize;
            let mut buf = vec![0; n];
            if prior.as_mut().is_some_and(|f| {
                f.seek(SeekFrom::Start(offset))
                    .and_then(|_| f.read_exact(&mut buf))
                    .is_ok()
            }) && hex::encode(Sha256::digest(&buf)) == *h
            {
                reused += n;
            } else {
                buf = fetch(&repo, &format!("block-{h}"), n).await?;
                ensure!(
                    buf.len() == n && hex::encode(Sha256::digest(&buf)) == *h,
                    "invalid block"
                );
            }
            file.write_all(&buf)?;
        }
        file.sync_all()?;
    }
    verify(dest, &bytes)?;
    offer.persist(state)?;
    staging::finish(state, dest, &bytes, reused)?;
    Ok(reused)
}
