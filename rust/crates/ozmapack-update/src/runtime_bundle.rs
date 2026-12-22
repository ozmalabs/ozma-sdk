//! TUF-authorized runtime bundle retrieval and immutable local caching.
use anyhow::{ensure, Context, Result};
use futures_util::TryStreamExt;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    os::unix::fs::{MetadataExt, PermissionsExt},
    path::{Path, PathBuf},
};
use tough::{Repository, TargetName};

const MANIFEST_LIMIT: usize = 1 << 20;
const BUNDLE_LIMIT: u64 = 2 << 30;

#[derive(Debug, Clone)]
pub struct RuntimeBundle {
    pub version: String,
    pub target: String,
    pub path: PathBuf,
    pub sha256: String,
    pub length: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: String,
    bundles: Vec<Entry>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    version: String,
    target: String,
    #[serde(default)]
    profile: Option<String>,
    #[serde(default)]
    arch: Option<String>,
    length: u64,
    sha256: String,
}

fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value.bytes().all(|b| b.is_ascii_hexdigit())
        && value == value.to_ascii_lowercase()
}

async fn tuf_bytes(repo: &Repository, name: &str, max: u64) -> Result<Vec<u8>> {
    let name = TargetName::new(name)?;
    // Only accept targets explicitly present in the designated, terminating runtime role.
    let roles = &repo
        .targets()
        .signed
        .delegations
        .as_ref()
        .context("missing delegations")?
        .roles;
    let role = roles
        .iter()
        .find(|r| r.name == "runtime")
        .context("missing runtime delegation")?;
    ensure!(role.terminating, "runtime delegation must be terminating");
    ensure!(
        matches!(&role.paths, tough::schema::PathSet::Paths(paths) if paths.len() == 1 && paths[0].value() == "runtime/*"),
        "runtime role path must be runtime/*"
    );
    let delegated = repo.targets().signed.delegated_targets("runtime")?;
    let authorized = delegated
        .signed
        .targets
        .get(&name)
        .context("outside Runtime delegation")?;
    let selected = repo.targets().signed.find_target(&name, false)?;
    ensure!(
        authorized.length == selected.length && authorized.hashes.sha256 == selected.hashes.sha256,
        "Runtime target mismatch"
    );
    ensure!(selected.length <= max, "oversized Runtime target");
    let stream = repo
        .read_target(&name)
        .await?
        .context("missing Runtime target")?;
    futures_util::pin_mut!(stream);
    let mut bytes = Vec::with_capacity(selected.length as usize);
    while let Some(chunk) = stream.try_next().await? {
        ensure!(
            bytes.len() as u64 + chunk.len() as u64 <= max,
            "oversized Runtime target"
        );
        bytes.extend_from_slice(&chunk);
    }
    ensure!(
        bytes.len() as u64 == selected.length,
        "Runtime target length mismatch"
    );
    Ok(bytes)
}

/// Select the greatest numeric version not below `minimum`, then cache its
/// exact TUF-authorized target. Cache objects are content-addressed and never overwritten.
pub async fn fetch_runtime_bundle(
    repo: &Repository,
    cache: &Path,
    minimum: &str,
) -> Result<RuntimeBundle> {
    fetch_runtime_bundle_for(repo, cache, minimum, None, None).await
}

/// Fetch a bundle matching the optional profile and architecture constraints.
pub async fn fetch_runtime_bundle_for(
    repo: &Repository,
    cache: &Path,
    minimum: &str,
    profile: Option<&str>,
    arch: Option<&str>,
) -> Result<RuntimeBundle> {
    let manifest_bytes = tuf_bytes(repo, "runtime/index.json", MANIFEST_LIMIT as u64).await?;
    let manifest: Manifest = serde_json::from_slice(&manifest_bytes)?;
    ensure!(
        manifest.schema == "org.ozma.runtime-bundles/1",
        "unsupported runtime index"
    );
    let min = version_key(minimum)?;
    let mut entries = Vec::new();
    let mut seen_versions = std::collections::HashSet::new();
    let mut retained = std::collections::HashSet::new();
    for entry in manifest.bundles {
        ensure!(
            entry.target.starts_with("runtime/")
                && (9..=256).contains(&entry.target.len())
                && entry.target[8..]
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
                && !matches!(&entry.target[8..], "." | ".." | "index.json")
                && entry.length > 0
                && entry.length <= BUNDLE_LIMIT
                && valid_digest(&entry.sha256),
            "invalid runtime entry"
        );
        let key = version_key(&entry.version)?;
        ensure!(
            seen_versions.insert((entry.profile.clone(), entry.arch.clone(), key.clone())),
            "ambiguous runtime version"
        );
        retained.insert(entry.sha256.clone());
        if key >= min
            && profile.is_none_or(|v| entry.profile.as_deref() == Some(v))
            && arch.is_none_or(|v| entry.arch.as_deref() == Some(v))
        {
            entries.push((key, entry));
        }
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    ensure!(
        entries.len() < 2 || entries[entries.len() - 1].0 != entries[entries.len() - 2].0,
        "specify runtime profile and architecture"
    );
    let (_, entry) = entries.pop().context("no runtime version meets minimum")?;
    // Verify the exact target's current TUF metadata before considering a cache hit.
    let auth_name = TargetName::new(&entry.target)?;
    let authorized = repo
        .targets()
        .signed
        .delegated_targets("runtime")?
        .signed
        .targets
        .get(&auth_name)
        .context("outside Runtime delegation")?;
    let selected = repo.targets().signed.find_target(&auth_name, false)?;
    ensure!(
        authorized.length == entry.length
            && hex::encode(&*authorized.hashes.sha256) == entry.sha256
            && selected.length == entry.length
            && hex::encode(&*selected.hashes.sha256) == entry.sha256,
        "bundle does not match TUF authorization"
    );
    if cache.exists() {
        let meta = fs::symlink_metadata(cache)?;
        ensure!(
            meta.is_dir() && !meta.file_type().is_symlink() && meta.mode() & 0o077 == 0,
            "cache must be a private, non-symlink directory"
        );
    } else {
        fs::create_dir(cache)?;
        fs::set_permissions(cache, fs::Permissions::from_mode(0o700))?;
    }
    let path = cache.join(&entry.sha256);
    match fs::symlink_metadata(&path) {
        Ok(meta) => {
            ensure!(
                meta.is_file() && !meta.file_type().is_symlink(),
                "cache object must be regular file"
            );
            ensure!(
                verify_file(&path, entry.length, &entry.sha256)?,
                "invalid cache object"
            );
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            let data = tuf_bytes(repo, &entry.target, entry.length).await?;
            ensure!(
                data.len() as u64 == entry.length
                    && hex::encode(Sha256::digest(&data)) == entry.sha256,
                "runtime bundle digest mismatch"
            );
            let temp = tempfile::NamedTempFile::new_in(cache)?;
            let tmp = temp.path().to_path_buf();
            let mut file = OpenOptions::new().write(true).open(&tmp)?;
            file.write_all(&data)?;
            file.sync_all()?;
            ensure!(
                verify_file(&tmp, entry.length, &entry.sha256)?,
                "cache readback mismatch"
            );
            match fs::hard_link(&tmp, &path) {
                Ok(()) => {}
                Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => ensure!(
                    verify_file(&path, entry.length, &entry.sha256)?,
                    "racing cache object mismatch"
                ),
                Err(err) => return Err(err.into()),
            }
            File::open(cache)?.sync_all()?;
        }
        Err(e) => return Err(e.into()),
    }
    gc_cache(cache, &retained)?;
    Ok(RuntimeBundle {
        version: entry.version,
        target: entry.target,
        path,
        sha256: entry.sha256,
        length: entry.length,
    })
}

// Only remove verified regular objects with canonical digest names. Leave unknown,
// malformed, and non-regular entries untouched rather than following or deleting them.
fn gc_cache(cache: &Path, keep: &std::collections::HashSet<String>) -> Result<()> {
    for item in fs::read_dir(cache)? {
        let item = item?;
        let name = item.file_name();
        let Some(name) = name.to_str() else { continue };
        if keep.contains(name) || !valid_digest(name) {
            continue;
        }
        let path = item.path();
        let meta = fs::symlink_metadata(&path)?;
        if !meta.is_file() || meta.file_type().is_symlink() {
            continue;
        }
        // Delete only objects whose content agrees with their address.
        if let Ok(mut file) = File::open(&path) {
            let mut hash = Sha256::new();
            if std::io::copy(&mut file, &mut hash).is_ok() && hex::encode(hash.finalize()) == name {
                fs::remove_file(path)?;
            }
        }
    }
    File::open(cache)?.sync_all()?;
    Ok(())
}

fn verify_file(path: &Path, length: u64, expected: &str) -> Result<bool> {
    ensure!(fs::symlink_metadata(path)?.is_file(), "unsafe cache object");
    let mut file = File::open(path)?;
    ensure!(file.metadata()?.len() == length, "cache length mismatch");
    let mut hash = Sha256::new();
    std::io::copy(&mut file, &mut hash)?;
    Ok(hex::encode(hash.finalize()) == expected)
}

fn version_key(version: &str) -> Result<Vec<u64>> {
    ensure!(
        !version.contains('-') && !version.contains('+'),
        "prerelease/build runtime versions are not allowed"
    );
    let core = version.strip_prefix('v').unwrap_or(version);
    ensure!(!core.is_empty(), "invalid runtime version");
    core.split('.')
        .map(|part| {
            ensure!(
                !part.is_empty() && part.bytes().all(|b| b.is_ascii_digit()),
                "invalid runtime version"
            );
            Ok(part.parse()?)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_are_numeric_not_lexicographic() {
        assert!(version_key("1.10.0").unwrap() > version_key("1.9.99").unwrap());
        assert!(version_key("v2.3.4-rc1").is_err());
    }

    #[test]
    fn malformed_versions_and_digests_rejected() {
        assert!(version_key("1..2").is_err());
        assert!(version_key("1.x").is_err());
        assert!(!valid_digest(&"A".repeat(64)));
        assert!(valid_digest(&"a".repeat(64)));
    }

    #[test]
    fn cached_file_requires_exact_bytes() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("bundle");
        fs::write(&path, b"verified payload").unwrap();
        let hash = hex::encode(Sha256::digest(b"verified payload"));
        assert!(verify_file(&path, 16, &hash).unwrap());
        assert!(verify_file(&path, 15, &hash).is_err());
        assert!(!verify_file(&path, 16, &hex::encode(Sha256::digest(b"other"))).unwrap());
    }

    #[test]
    fn gc_removes_only_verified_addressed_objects() {
        let dir = tempfile::tempdir().unwrap();
        let bytes = b"old verified object";
        let digest = hex::encode(Sha256::digest(bytes));
        fs::write(dir.path().join(&digest), bytes).unwrap();
        fs::write(dir.path().join("unknown"), bytes).unwrap();
        gc_cache(
            dir.path(),
            &std::collections::HashSet::from([digest.clone()]),
        )
        .unwrap();
        assert!(dir.path().join(&digest).exists());
        gc_cache(dir.path(), &Default::default()).unwrap();
        assert!(!dir.path().join(digest).exists());
        assert!(dir.path().join("unknown").exists());
    }
}
