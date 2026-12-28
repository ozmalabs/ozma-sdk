//! Independent read-only OzmaPack v1 range decoder. Pin the head externally.
//! The optional `aligned` feature adds `AlignedPackage`
//! for stable local volumes, without changing compact or thin opening.
#![forbid(unsafe_code)]
#[cfg(feature = "aligned")]
mod aligned;
#[cfg(feature = "aligned")]
pub use aligned::AlignedPackage;
use rusqlite::{limits::Limit, params, Connection, OpenFlags};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{io::Error, path::Path};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
fn check(ok: bool) -> Result<()> {
    if !ok {
        return Err(Error::other("invalid OzmaPack").into());
    }
    Ok(())
}
fn hash(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}
pub struct Package(Connection);

/// Caller-selected identity, including the expected historical revision.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ReadPin<'a> {
    pub package: &'a str,
    pub point: &'a str,
    pub resource: &'a str,
    pub representation: &'a str,
    pub revision: &'a str,
}

/// Remaining external attempts and full-leaf bytes. Reuse across reads.
pub struct LeafBudget {
    pub calls: u64,
    pub bytes: u64,
}

pub struct LeafRequest<'a> {
    pub pin: ReadPin<'a>,
    pub digest: &'a str,
    pub size: u64,
    pub resource_offset: u64,
    pub leaf_offset: u64,
    pub length: u64,
}

struct Thin<'a> {
    pin: ReadPin<'a>,
    start: u64,
    budget: &'a mut LeafBudget,
    fetch: &'a mut (dyn FnMut(LeafRequest<'_>) -> Result<Vec<u8>> + 'a),
}

enum Source<'a> {
    Compact,
    Thin(Thin<'a>),
    #[cfg(feature = "aligned")]
    Aligned(&'a aligned::Volume, ReadPin<'a>),
}

struct Traversal<'a> {
    out: Vec<u8>,
    source: Source<'a>,
}

impl Package {
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        Self::catalog(db, 1)
    }

    fn catalog(db: Connection, version: i64) -> Result<Self> {
        db.set_limit(Limit::SQLITE_LIMIT_LENGTH, 3 * 1024 * 1024)?;
        db.execute_batch("PRAGMA trusted_schema=OFF;")?;
        check(
            db.query_row("PRAGMA application_id", [], |r| r.get::<_, i64>(0))? == 0x4f5a504b
                && db.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))? == version,
        )?;
        Ok(Self(db))
    }
    pub fn head(&self) -> Result<String> {
        Ok(self.0.query_row(
            "SELECT hash FROM generations ORDER BY seq DESC LIMIT 1",
            [],
            |r| r.get(0),
        )?)
    }
    pub fn read(
        &self,
        point: &str,
        key: &str,
        rep: &str,
        offset: u64,
        length: u64,
    ) -> Result<Vec<u8>> {
        self.read_inner(point, key, rep, offset, length, Source::Compact)
    }

    /// Read a Python thin export. Authorize each requested slice before returning
    /// its entire leaf. Errors stop the read; attempted calls are never refunded.
    /// Branches must be local. A local leaf in a thin catalog is an error.
    pub fn read_thin(
        &self,
        pin: ReadPin<'_>,
        offset: u64,
        length: u64,
        budget: &mut LeafBudget,
        mut fetch: impl FnMut(LeafRequest<'_>) -> Result<Vec<u8>>,
    ) -> Result<Vec<u8>> {
        self.read_inner(
            pin.point,
            pin.resource,
            pin.representation,
            offset,
            length,
            Source::Thin(Thin {
                pin,
                start: offset,
                budget,
                fetch: &mut fetch,
            }),
        )
    }

    fn read_inner(
        &self,
        point: &str,
        key: &str,
        rep: &str,
        offset: u64,
        length: u64,
        source: Source<'_>,
    ) -> Result<Vec<u8>> {
        check(length <= 8388608)?;
        let (rev,kind,text,root,size,h):(String,String,String,String,u64,u32)=self.0.query_row("SELECT r.hash,r.kind,r.metadata,r.root,r.size,r.height FROM revisions r WHERE r.resource=?1 AND r.rep=?2 AND r.hash=(SELECT revision FROM changes WHERE resource=?1 AND rep=?2 AND seq<=(SELECT seq FROM generations WHERE hash=?3) ORDER BY seq DESC LIMIT 1)",params![key,rep,point],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?)))?;
        check(
            h <= 16
                && hash(&serde_json::to_vec(&json!([
                    "revision", key, rep, kind, text, root, size, h
                ]))?)
                    == rev,
        )?;
        let n = length.min(size.saturating_sub(offset));
        let pin = match &source {
            Source::Compact => None,
            Source::Thin(t) => Some(t.pin),
            #[cfg(feature = "aligned")]
            Source::Aligned(_, pin) => Some(*pin),
        };
        if let Some(pin) = pin {
            check(
                rev == pin.revision
                    && self.0.query_row(
                        "SELECT count(*)=1 AND min(id)=? FROM package",
                        [pin.package],
                        |r| r.get::<_, bool>(0),
                    )?,
            )?;
            if n == 0 && matches!(source, Source::Thin(_)) {
                return Ok(Vec::new());
            }
        }
        let mut state = Traversal {
            out: Vec::new(),
            source,
        };
        self.part(&root, size, h, offset, n, &mut state)?;
        check(state.out.len() as u64 == n)?;
        Ok(state.out)
    }
    fn part(
        &self,
        key: &str,
        size: u64,
        h: u32,
        mut offset: u64,
        mut count: u64,
        state: &mut Traversal<'_>,
    ) -> Result<()> {
        let bytes: Vec<u8> = if let (0, Source::Thin(t)) = (h, &mut state.source) {
            check(
                size <= 65536
                    && key.len() == 64
                    && key.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')),
            )?;
            check(!self.0.query_row(
                "SELECT EXISTS(SELECT 1 FROM blocks WHERE hash=?)",
                [key],
                |r| r.get::<_, bool>(0),
            )?)?;
            if t.budget.calls == 0 || t.budget.bytes < size {
                return Err(Error::other("external leaf budget exhausted").into());
            }
            t.budget.calls -= 1;
            t.budget.bytes -= size;
            (t.fetch)(LeafRequest {
                pin: t.pin,
                digest: key,
                size,
                resource_offset: t.start + state.out.len() as u64,
                leaf_offset: offset,
                length: count,
            })?
        } else {
            match &state.source {
                #[cfg(feature = "aligned")]
                Source::Aligned(volume, _) => volume.block(&self.0, key)?,
                _ => self.0.query_row(
                    "SELECT data FROM blocks WHERE hash=? AND length(data)<=65536",
                    [key],
                    |r| r.get(0),
                )?,
            }
        };
        if h == 0 {
            check(
                bytes.len() as u64 == size
                    && format!(
                        "{:x}",
                        Sha256::new()
                            .chain_update([0])
                            .chain_update(&bytes)
                            .finalize()
                    ) == key,
            )?;
            if count > 0 {
                state
                    .out
                    .extend_from_slice(&bytes[offset as usize..(offset + count) as usize]);
            }
            return Ok(());
        }
        check(hash(&bytes) == key)?;
        let (tag, children): (String, Vec<(String, u64)>) = serde_json::from_slice(&bytes)?;
        #[cfg(feature = "aligned")]
        if matches!(state.source, Source::Aligned(..)) {
            check(serde_json::to_vec(&(&tag, &children))? == bytes)?;
        }
        check(
            tag == "branch"
                && !children.is_empty()
                && children.len() <= 64
                && children.iter().all(|(k, n)| k.len() == 64 && *n > 0)
                && children.iter().try_fold(0u64, |s, c| s.checked_add(c.1)) == Some(size),
        )?;
        for (child, n) in children {
            if offset < n && count > 0 {
                let take = count.min(n - offset);
                self.part(&child, n, h - 1, offset, take, state)?;
                count -= take;
            }
            offset = offset.saturating_sub(n);
        }
        Ok(())
    }
}
