pub mod actions;
pub mod admin;
pub mod admission;
pub mod control;
pub mod execution;
pub mod pump;
pub mod recurring;
pub mod schedule;
pub mod schema;
pub mod worker;

use rusqlite::{OptionalExtension, Transaction};
use sha2::{Digest, Sha256};

/// Enqueue an immutable byte message in the caller's transaction.
///
/// Errors map to HTTP-style status codes: malformed input (400), identity conflict
/// (409), or unavailable/closed/full queue (503).
pub fn enqueue(
    tx: &Transaction<'_>,
    channel: &str,
    id: &str,
    body: &[u8],
    now_ns: i64,
) -> Result<(), u16> {
    match try_enqueue(tx, channel, id, body, now_ns) {
        Ok(true) => Ok(()),
        Ok(false) => Err(503),
        Err(status) => Err(status),
    }
}

pub(crate) fn try_enqueue(
    tx: &Transaction<'_>,
    channel: &str,
    id: &str,
    body: &[u8],
    now_ns: i64,
) -> Result<bool, u16> {
    if !valid_name(channel) || !valid_name(id) || now_ns < 0 || body.len() > 1_048_576 {
        return Err(400);
    }
    let digest = Sha256::digest(body);
    let existing: Option<Vec<u8>> = tx
        .query_row(
            "SELECT digest FROM ozmaqueue WHERE channel=?1 AND id=?2",
            [channel, id],
            |row| row.get(0),
        )
        .optional()
        .map_err(|_| 503u16)?;
    if let Some(old) = existing {
        return if old.as_slice() == digest.as_slice() {
            Ok(true)
        } else {
            Err(409)
        };
    }
    let policy: Option<(Option<i64>, Option<i64>, String)> = tx
        .query_row(
            "SELECT max_items,max_bytes,state FROM ozmaqueue_policy WHERE channel=?1",
            [channel],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()
        .map_err(|_| 503u16)?;
    if let Some((max_items, max_bytes, state)) = policy {
        if state != "active" {
            return Ok(false);
        }
        tx.execute("UPDATE ozmaqueue SET status='expired',body=NULL,checkpoint=NULL,token=NULL WHERE channel=?1 AND expires_ns IS NOT NULL AND expires_ns<=?2 AND status IN ('ready','leased','running')", (channel, now_ns)).map_err(|_| 503u16)?;
        let (count, size): (i64, i64) = tx.query_row(
            "SELECT count(*),coalesce(sum(length(body)),0) FROM ozmaqueue WHERE channel=?1 AND body IS NOT NULL",
            [channel], |r| Ok((r.get(0)?, r.get(1)?)),
        ).map_err(|_| 503u16)?;
        if max_items.is_some_and(|n| count >= n)
            || max_bytes.is_some_and(|n| size.saturating_add(body.len() as i64) > n)
        {
            return Ok(false);
        }
    }
    let inserted = tx.execute("INSERT INTO ozmaqueue(channel,id,body,digest,status,ready,attempts) VALUES(?1,?2,?3,?4,'ready',?5,0)", rusqlite::params![channel,id,body,digest.as_slice(),now_ns]).map_err(|_| 503u16)?;
    if inserted != 1 {
        return Err(503);
    }
    Ok(true)
}

fn valid_name(s: &str) -> bool {
    !s.is_empty() && s.len() <= 255 && !s.as_bytes().contains(&0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rusqlite::Connection;
    fn db() -> Connection {
        let c = Connection::open_in_memory().unwrap();
        c.execute_batch("CREATE TABLE ozmaqueue(seq INTEGER PRIMARY KEY,channel TEXT NOT NULL,id TEXT NOT NULL,body BLOB,digest BLOB NOT NULL,status TEXT NOT NULL,ready INTEGER NOT NULL,token TEXT,attempts INTEGER NOT NULL,expires_ns INTEGER,checkpoint TEXT,UNIQUE(channel,id)); CREATE TABLE ozmaqueue_policy(channel TEXT PRIMARY KEY,max_items INTEGER,max_bytes INTEGER,slots INTEGER,state TEXT NOT NULL DEFAULT 'active');").unwrap();
        c
    }
    #[test]
    fn digest_conflict_and_idempotency() {
        let mut c = db();
        let t = c.transaction().unwrap();
        enqueue(&t, "c", "i", b"a", 1).unwrap();
        enqueue(&t, "c", "i", b"a", 1).unwrap();
        assert_eq!(enqueue(&t, "c", "i", b"b", 1), Err(409));
    }
    #[test]
    fn quota_and_expiry() {
        let mut c = db();
        c.execute("INSERT INTO ozmaqueue_policy(channel,max_items,max_bytes,state) VALUES('c',1,10,'active')",[]).unwrap();
        let t = c.transaction().unwrap();
        enqueue(&t, "c", "old", b"x", 1).unwrap();
        t.execute("UPDATE ozmaqueue SET expires_ns=2 WHERE id='old'", [])
            .unwrap();
        enqueue(&t, "c", "new", b"y", 2).unwrap();
        assert_eq!(enqueue(&t, "c", "third", b"z", 2), Err(503));
    }
    #[test]
    fn byte_quota() {
        let mut c = db();
        c.execute(
            "INSERT INTO ozmaqueue_policy(channel,max_bytes,state) VALUES('bytes',2,'active')",
            [],
        )
        .unwrap();
        let t = c.transaction().unwrap();
        enqueue(&t, "bytes", "first", b"ab", 1).unwrap();
        assert_eq!(enqueue(&t, "bytes", "second", b"c", 1), Err(503));
    }

    #[test]
    fn retirement_rollback_and_invalid() {
        let mut c = db();
        c.execute(
            "INSERT INTO ozmaqueue_policy(channel,state) VALUES('c','draining')",
            [],
        )
        .unwrap();
        let t = c.transaction().unwrap();
        assert_eq!(enqueue(&t, "c", "i", b"x", 1), Err(503));
        assert_eq!(enqueue(&t, "", "i", b"x", 1), Err(400));
        drop(t);
        let t = c.transaction().unwrap();
        enqueue(&t, "open", "i", b"x", 1).unwrap();
        drop(t);
        assert_eq!(
            c.query_row("SELECT count(*) FROM ozmaqueue", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            0
        );
    }
}
