//! Independent read-only OzmaPack v1 range decoder. Pin the head externally.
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
impl Package {
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        db.set_limit(Limit::SQLITE_LIMIT_LENGTH, 3 * 1024 * 1024)?;
        db.execute_batch("PRAGMA trusted_schema=OFF;")?;
        check(
            db.query_row("PRAGMA application_id", [], |r| r.get::<_, i64>(0))? == 0x4f5a504b
                && db.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))? == 1,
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
        check(length <= 8388608)?;
        let (rev,kind,text,root,size,h):(String,String,String,String,u64,u32)=self.0.query_row("SELECT r.hash,r.kind,r.metadata,r.root,r.size,r.height FROM revisions r WHERE r.resource=?1 AND r.rep=?2 AND r.hash=(SELECT revision FROM changes WHERE resource=?1 AND rep=?2 AND seq<=(SELECT seq FROM generations WHERE hash=?3) ORDER BY seq DESC LIMIT 1)",params![key,rep,point],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?)))?;
        check(
            h <= 16
                && hash(&serde_json::to_vec(&json!([
                    "revision", key, rep, kind, text, root, size, h
                ]))?)
                    == rev,
        )?;
        let mut out = Vec::new();
        let n = length.min(size.saturating_sub(offset));
        self.part(&root, size, h, offset, n, &mut out)?;
        check(out.len() as u64 == n)?;
        Ok(out)
    }
    fn part(
        &self,
        key: &str,
        size: u64,
        h: u32,
        mut offset: u64,
        mut count: u64,
        out: &mut Vec<u8>,
    ) -> Result<()> {
        let bytes: Vec<u8> = self.0.query_row(
            "SELECT data FROM blocks WHERE hash=? AND length(data)<=65536",
            [key],
            |r| r.get(0),
        )?;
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
                out.extend_from_slice(&bytes[offset as usize..(offset + count) as usize]);
            }
            return Ok(());
        }
        check(hash(&bytes) == key)?;
        let (tag, children): (String, Vec<(String, u64)>) = serde_json::from_slice(&bytes)?;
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
                self.part(&child, n, h - 1, offset, take, out)?;
                count -= take;
            }
            offset = offset.saturating_sub(n);
        }
        Ok(())
    }
}
