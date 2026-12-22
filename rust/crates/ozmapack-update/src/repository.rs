//! Private, single-repository host state. Never store this on distribution media.
use super::{Release, LIMIT};
use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File},
    io::Write,
    path::Path,
};
use tough::{Repository, RepositoryLoader};
use url::Url;

pub fn lock(state: &Path) -> Result<File> {
    let file = File::options()
        .write(true)
        .create(true)
        .truncate(false)
        .open(state.join("update.lock"))?;
    fs2::FileExt::try_lock_exclusive(&file).context("update state busy")?;
    Ok(file)
}

pub fn publish(dir: &Path, name: &str, bytes: &[u8]) -> Result<()> {
    let tmp = dir.join(format!(".{name}.pending"));
    if tmp.try_exists()? {
        fs::remove_file(&tmp)?;
    }
    let mut file = File::create_new(&tmp)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    fs::rename(tmp, dir.join(name))?;
    File::open(dir)?.sync_all()?;
    Ok(())
}

pub async fn load(root: &[u8], state: &Path, url: Url) -> Result<Repository> {
    let anchor = hex::encode(Sha256::digest(root));
    let binding = state.join("bootstrap.sha256");
    let cached = state.join("root.json");
    if !binding.try_exists()? {
        ensure!(!cached.try_exists()?, "unbound root state");
        publish(state, "root.json", root)?;
        publish(state, "bootstrap.sha256", anchor.as_bytes())?;
    }
    ensure!(
        fs::read_to_string(binding)? == anchor,
        "wrong bootstrap root"
    );
    // tough starts each refresh from the supplied root, even with a datastore.
    // Never silently revert to the factory root after a missing or torn write.
    ensure!(
        cached.metadata()?.len() <= LIMIT as u64,
        "oversized trusted root"
    );
    let trusted = fs::read(&cached)?;
    let repo = RepositoryLoader::new(&trusted, url.join("metadata/")?, url.join("targets/")?)
        .datastore(state)
        .load()
        .await?;
    File::open(cached)?.sync_all()?;
    File::open(state)?.sync_all()?;
    ensure!(
        repo.root().signed.consistent_snapshot,
        "consistent snapshots required"
    );
    let top = &repo.targets().signed;
    let roles = &top
        .delegations
        .as_ref()
        .context("missing delegations")?
        .roles;
    ensure!(
        roles
            .first()
            .is_some_and(|r| r.name == "core" && r.terminating)
            && roles.iter().filter(|r| r.name == "core").count() == 1,
        "expected first terminating Core role"
    );
    ensure!(
        !top.targets
            .contains_key(&tough::TargetName::new("core.json")?),
        "shadowed descriptor"
    );
    Ok(repo)
}

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Offer {
    target: String,
    sequence: u64,
    descriptor_sha256: String,
}
impl Offer {
    pub fn new(r: &Release, bytes: &[u8]) -> Self {
        Self {
            target: r.target.clone(),
            sequence: r.sequence,
            descriptor_sha256: hex::encode(Sha256::digest(bytes)),
        }
    }
    fn name(&self) -> String {
        format!(
            "offer-{}.json",
            hex::encode(Sha256::digest(self.target.as_bytes()))
        )
    }
    pub fn check(&self, state: &Path) -> Result<()> {
        let path = state.join(self.name());
        if path.try_exists()? {
            let prior: Self = serde_json::from_slice(&fs::read(path)?)?;
            ensure!(
                prior.target == self.target && (prior.sequence < self.sequence || prior == *self),
                "staged sequence conflict"
            );
        }
        Ok(())
    }
    pub fn persist(&self, state: &Path) -> Result<()> {
        publish(state, &self.name(), &serde_json::to_vec(self)?)
    }
    pub fn current(&self, state: &Path) -> Result<bool> {
        Ok(serde_json::from_slice::<Self>(&fs::read(state.join(self.name()))?)? == *self)
    }
}
