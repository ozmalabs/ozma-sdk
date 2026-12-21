//! Authorization helpers for host-authenticated principals.

use rusqlite::{OptionalExtension, Transaction};

/// Return the pin for an application the principal is granted access to.
/// Both the application's capability and kind must match `kind`.
pub fn granted_pin(
    tx: &Transaction<'_>,
    user: &str,
    app: &str,
    kind: &str,
) -> Result<Option<String>, u16> {
    if user.is_empty() || user == "guest" {
        return Ok(None);
    }
    tx.query_row(
        "SELECT a.pin FROM grants g JOIN apps a ON a.id=g.app
         WHERE g.name=?1 AND g.app=?2 AND g.capability=?3 AND a.kind=?3 LIMIT 1",
        (user, app, kind),
        |row| row.get(0),
    )
    .optional()
    .map_err(|_| 503)
}

/// Effective live-draw authority for one authenticated principal.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Authority {
    pub generation: i64,
    pub edit: bool,
    pub control: bool,
    pub notes_pin: Option<String>,
}

/// Resolve draw and optional notes authority for `user` against the supplied draw pin.
pub fn projection(tx: &Transaction<'_>, user: &str, pin: &str) -> Result<Authority, u16> {
    if user.is_empty() || user == "guest" {
        return Err(403);
    }
    let draw_pin = granted_pin(tx, user, "draw", "draw")?.ok_or(403u16)?;
    if draw_pin != pin {
        return Err(403);
    }
    let notes_pin = granted_pin(tx, user, "notes", "notes")?;
    let (generation, edit, control) = if notes_pin.is_some() {
        match tx
            .query_row(
                "SELECT generation, edit, control FROM live_policy WHERE name=?1",
                [user],
                |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, i64>(1)?,
                        row.get::<_, i64>(2)?,
                    ))
                },
            )
            .optional()
            .map_err(|_| 503u16)?
        {
            Some((generation, edit, control))
                if generation >= 0 && (0..=1).contains(&edit) && (0..=1).contains(&control) =>
            {
                (generation, edit == 1, control == 1)
            }
            Some(_) => return Err(503),
            None => (0, false, false),
        }
    } else {
        (0, false, false)
    };
    Ok(Authority {
        generation,
        edit,
        control,
        notes_pin,
    })
}

impl Authority {
    /// Check generation and the requested mutation permission.
    pub fn require(&self, op: &str, generation: i64) -> Result<(), u16> {
        if generation != self.generation {
            return Err(409);
        }
        match op {
            "edit" if self.edit => Ok(()),
            "control" if self.control => Ok(()),
            "edit" | "control" => Err(403),
            _ => Err(403),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rusqlite::Connection;

    fn db() -> Connection {
        let c = Connection::open_in_memory().unwrap();
        c.execute_batch(
            "CREATE TABLE apps(id TEXT PRIMARY KEY, kind TEXT, pin TEXT);
          CREATE TABLE grants(name TEXT, app TEXT, capability TEXT);
          CREATE TABLE live_policy(name TEXT, generation INTEGER, edit INTEGER, control INTEGER);
          INSERT INTO apps VALUES('draw','draw','dp'),('notes','notes','np');
          INSERT INTO grants VALUES('alice','draw','draw'),('alice','notes','notes');",
        )
        .unwrap();
        c
    }

    #[test]
    fn grants_require_identity_and_matching_capability_and_kind() {
        let mut c = db();
        let tx = c.transaction().unwrap();
        assert_eq!(granted_pin(&tx, "", "draw", "draw").unwrap(), None);
        assert_eq!(granted_pin(&tx, "guest", "draw", "draw").unwrap(), None);
        assert_eq!(
            granted_pin(&tx, "alice", "draw", "draw")
                .unwrap()
                .as_deref(),
            Some("dp")
        );
        assert_eq!(granted_pin(&tx, "alice", "draw", "notes").unwrap(), None);
    }

    #[test]
    fn projection_checks_draw_and_fails_closed_on_invalid_policy() {
        let mut c = db();
        {
            let tx = c.transaction().unwrap();
            assert_eq!(projection(&tx, "alice", "wrong").unwrap_err(), 403);
            assert_eq!(
                projection(&tx, "alice", "dp").unwrap().notes_pin.as_deref(),
                Some("np")
            );
        }
        c.execute("INSERT INTO live_policy VALUES('alice',4,1,0)", [])
            .unwrap();
        {
            let tx = c.transaction().unwrap();
            let a = projection(&tx, "alice", "dp").unwrap();
            assert_eq!(a.generation, 4);
            assert!(a.edit);
            assert!(!a.control);
            assert_eq!(a.require("edit", 3), Err(409));
            assert_eq!(a.require("control", 4), Err(403));
        }
        c.execute("UPDATE live_policy SET edit=2 WHERE name='alice'", [])
            .unwrap();
        let tx = c.transaction().unwrap();
        assert_eq!(projection(&tx, "alice", "dp").unwrap_err(), 503);
    }
}
