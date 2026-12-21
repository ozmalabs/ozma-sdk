/// Create or upgrade the OzmaQueue schema.
pub fn migrate(db: &mut rusqlite::Connection) -> rusqlite::Result<()> {
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let db = &tx;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS ozmaqueue(
            seq INTEGER PRIMARY KEY, channel TEXT NOT NULL, id TEXT NOT NULL,
            body BLOB, digest BLOB NOT NULL, status TEXT NOT NULL, ready INTEGER NOT NULL,
            token TEXT, attempts INTEGER NOT NULL, UNIQUE(channel,id));
         CREATE INDEX IF NOT EXISTS ozmaqueue_ready ON ozmaqueue(channel,status,ready,seq);
         CREATE TABLE IF NOT EXISTS ozmaqueue_audit(seq INTEGER PRIMARY KEY, channel TEXT NOT NULL, message_id TEXT NOT NULL, at INTEGER NOT NULL, actor TEXT NOT NULL, outcome TEXT NOT NULL);
         CREATE TABLE IF NOT EXISTS ozmaqueue_controls(
             channel TEXT PRIMARY KEY, paused INTEGER NOT NULL DEFAULT 0,
             manual INTEGER NOT NULL DEFAULT 0);
         CREATE TABLE IF NOT EXISTS ozmaqueue_policy(channel TEXT PRIMARY KEY, max_items INTEGER, max_bytes INTEGER, slots INTEGER, state TEXT NOT NULL DEFAULT 'active');"
    )?;
    let columns = {
        let mut stmt = db.prepare("PRAGMA table_info(ozmaqueue)")?;
        let names = stmt
            .query_map([], |row| row.get::<_, String>(1))?
            .collect::<rusqlite::Result<std::collections::HashSet<_>>>()?;
        names
    };
    for (column, kind) in [
        ("position", "INTEGER"),
        ("paused", "INTEGER NOT NULL DEFAULT 0"),
        ("completed", "INTEGER NOT NULL DEFAULT 0"),
        ("total", "INTEGER"),
        ("checkpoint", "TEXT"),
        ("yield_requested", "INTEGER NOT NULL DEFAULT 0"),
        ("expires_ns", "INTEGER"),
        ("control_epoch", "INTEGER NOT NULL DEFAULT 0"),
    ] {
        if !columns.contains(column) {
            db.execute_batch(&format!("ALTER TABLE ozmaqueue ADD COLUMN {column} {kind}"))?;
        }
    }
    db.execute_batch("CREATE INDEX IF NOT EXISTS ozmaqueue_expiry ON ozmaqueue(channel,expires_ns) WHERE expires_ns IS NOT NULL;
        CREATE TRIGGER IF NOT EXISTS ozmaqueue_epoch
            AFTER UPDATE OF paused,status ON ozmaqueue
            WHEN OLD.paused<>NEW.paused OR OLD.status<>NEW.status
            BEGIN
                SELECT CASE WHEN OLD.control_epoch>=9007199254740991
                    THEN RAISE(ABORT, 'control epoch overflow') END;
                UPDATE ozmaqueue SET control_epoch=OLD.control_epoch+1 WHERE seq=NEW.seq;
            END;")?;
    tx.commit()
}

#[cfg(test)]
mod tests {
    use super::migrate;

    #[test]
    fn upgrades_legacy_queue_preserves_row_and_increments_epoch() -> rusqlite::Result<()> {
        let mut db = rusqlite::Connection::open_in_memory()?;
        db.execute_batch(
            "CREATE TABLE ozmaqueue(
            seq INTEGER PRIMARY KEY, channel TEXT NOT NULL, id TEXT NOT NULL,
            body BLOB, digest BLOB NOT NULL, status TEXT NOT NULL, ready INTEGER NOT NULL,
            token TEXT, attempts INTEGER NOT NULL, UNIQUE(channel,id));
            INSERT INTO ozmaqueue(seq,channel,id,body,digest,status,ready,token,attempts)
            VALUES(1,'legacy','message',x'010203',x'aabb','ready',7,NULL,0);",
        )?;
        migrate(&mut db)?;
        migrate(&mut db)?;
        let row: (Vec<u8>, Vec<u8>, String, i64) = db.query_row(
            "SELECT body,digest,status,ready FROM ozmaqueue WHERE seq=1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )?;
        assert_eq!(row, (vec![1, 2, 3], vec![0xaa, 0xbb], "ready".into(), 7));
        db.execute("UPDATE ozmaqueue SET paused=1 WHERE seq=1", [])?;
        let epoch: i64 =
            db.query_row("SELECT control_epoch FROM ozmaqueue WHERE seq=1", [], |r| {
                r.get(0)
            })?;
        assert_eq!(epoch, 1);
        Ok(())
    }
}
