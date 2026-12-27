pub mod residual;

use rusqlite::Transaction;
use serde_json::Value;
use sha2::{Digest, Sha256};

fn canonical(value: &Value) -> Result<Vec<u8>, ()> {
    match value {
        Value::Null | Value::Bool(_) | Value::String(_) | Value::Number(_) => {
            if value.as_number().is_some_and(|n| n.is_f64()) {
                return Err(());
            }
            serde_json::to_vec(value).map_err(|_| ())
        }
        Value::Array(values) => {
            let mut out = Vec::from(*b"[");
            for (i, v) in values.iter().enumerate() {
                if i != 0 {
                    out.push(b',');
                }
                out.extend(canonical(v)?);
            }
            out.push(b']');
            Ok(out)
        }
        Value::Object(map) => {
            let mut keys: Vec<_> = map.keys().collect();
            keys.sort();
            let mut out = Vec::from(*b"{");
            for (i, key) in keys.into_iter().enumerate() {
                if i != 0 {
                    out.push(b',');
                }
                out.extend(serde_json::to_vec(key).map_err(|_| ())?);
                out.push(b':');
                out.extend(canonical(&map[key])?);
            }
            out.push(b'}');
            Ok(out)
        }
    }
}

/// Append a content-addressed ledger point to an existing delta_ledger table.
pub fn append(
    tx: &Transaction<'_>,
    scope: &str,
    kind: &str,
    reference: &Value,
) -> Result<String, u16> {
    if scope.is_empty() || kind.is_empty() {
        return Err(400);
    }
    let reference_bytes = canonical(reference).map_err(|_| 400u16)?;
    let parents: Vec<String> = tx
        .query_row(
            "SELECT point FROM delta_ledger WHERE scope=?1 ORDER BY seq DESC LIMIT 1",
            [scope],
            |row| row.get(0),
        )
        .optional()
        .map_err(|_| 503u16)?
        .into_iter()
        .collect();
    let identity = Value::Array(vec![
        Value::String(scope.into()),
        Value::String(kind.into()),
        reference.clone(),
        Value::Array(parents.iter().cloned().map(Value::String).collect()),
    ]);
    let bytes = canonical(&identity).map_err(|_| 400u16)?;
    let point = format!("{:x}", Sha256::digest(bytes));
    let parents_json = serde_json::to_string(&parents).map_err(|_| 503u16)?;
    let ref_text = String::from_utf8(reference_bytes).map_err(|_| 400u16)?;
    let inserted = tx
        .execute(
            "INSERT INTO delta_ledger(point,scope,kind,ref,parents) VALUES (?1,?2,?3,?4,?5)",
            rusqlite::params![point, scope, kind, ref_text, parents_json],
        )
        .map_err(|_| 503u16)?;
    if inserted != 1 {
        return Err(503u16);
    }
    Ok(point)
}

use rusqlite::OptionalExtension;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn nested_utf8_and_linked_point() {
        let mut db = rusqlite::Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE delta_ledger(seq INTEGER PRIMARY KEY AUTOINCREMENT,point TEXT NOT NULL UNIQUE,scope TEXT NOT NULL,kind TEXT NOT NULL,ref TEXT NOT NULL,parents TEXT NOT NULL);").unwrap();
        let tx = db.transaction().unwrap();
        let r: Value = serde_json::from_str(r#"{"z":{"é":"雪"},"a":[1,true]}"#).unwrap();
        let p = append(&tx, "s", "k", &r).unwrap();
        assert_eq!(
            p,
            "e9290db6b2d373e45c0a2e8bf509e28017d21117ad01c891b95e8ab4163f2b9c"
        );
        let p2 = append(&tx, "s", "k2", &Value::Null).unwrap();
        let parents: String = tx
            .query_row(
                "SELECT parents FROM delta_ledger WHERE point=?1",
                [p2],
                |x| x.get(0),
            )
            .unwrap();
        assert_eq!(parents, format!("[\"{}\"]", p));
        tx.rollback().unwrap();
        assert_eq!(
            db.query_row("SELECT count(*) FROM delta_ledger", [], |x| x
                .get::<_, i64>(0))
                .unwrap(),
            0
        );
    }
    #[test]
    fn rejects_float() {
        let db = rusqlite::Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE delta_ledger(seq INTEGER PRIMARY KEY AUTOINCREMENT,point TEXT UNIQUE,scope TEXT,kind TEXT,ref TEXT,parents TEXT);").unwrap();
        let tx = db.unchecked_transaction().unwrap();
        assert_eq!(
            append(&tx, "s", "k", &serde_json::json!({"n":1.5})),
            Err(400)
        );
    }
}
