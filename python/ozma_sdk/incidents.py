"""Owner-local, publication-triggered incident records and acknowledgement grants."""

import argparse
import json
from contextlib import closing
from pathlib import Path


def configure(db, app, pin):
    composition = app["composition"]
    policies = (
        [b for b in composition["bindings"] if "incident" in b]
        if "bindings" in composition
        else []
    )
    if not policies:
        return
    members = {m["id"]: m["target"] for m in composition["members"]}
    # Individual statements keep admission inside the existing transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS incident_policy(
      workspace TEXT, pin TEXT, binding TEXT, input TEXT, source_app TEXT, target_app TEXT,
      definition TEXT, capacity INTEGER, PRIMARY KEY(workspace,pin,binding))""")
    db.execute("""CREATE TABLE IF NOT EXISTS incident_ack_grants(
      name TEXT, workspace TEXT, pin TEXT, binding TEXT,
      PRIMARY KEY(name,workspace,pin,binding))""")
    db.execute("""CREATE TABLE IF NOT EXISTS incidents(
      name TEXT, workspace TEXT, pin TEXT, binding TEXT, id INTEGER,
      opened INTEGER, recovered INTEGER, recovered_version INTEGER, acknowledged INTEGER,
      PRIMARY KEY(name,workspace,pin,binding,id)) WITHOUT ROWID""")
    db.execute("""CREATE VIEW IF NOT EXISTS incident_authority AS
      SELECT p.workspace,p.pin,p.binding,g.name FROM incident_policy p
      JOIN grants g ON g.app=p.workspace AND g.capability='workspace'
      JOIN apps a ON a.id=g.app AND a.pin=p.pin AND a.kind='workspace'
      WHERE (SELECT count(*) FROM grants c JOIN apps s ON s.id=c.app
      WHERE c.name=g.name AND s.pin=p.pin AND c.capability='document' AND s.kind='document'
      AND c.app IN (p.source_app,p.target_app))=2""")
    db.execute("""CREATE VIEW IF NOT EXISTS incident_ack_allowed AS
      SELECT * FROM incident_ack_grants JOIN incident_authority USING(name,workspace,pin,binding)""")
    for event in ("DELETE", "UPDATE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS withdraw_ack_{event} AFTER {event} ON grants BEGIN
          DELETE FROM incident_ack_grants WHERE name=OLD.name AND EXISTS(
          SELECT 1 FROM incident_policy p WHERE p.workspace=incident_ack_grants.workspace AND p.pin=incident_ack_grants.pin
          AND p.binding=incident_ack_grants.binding AND OLD.app IN(p.workspace,p.source_app,p.target_app)); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS bound_incidents AFTER INSERT ON incidents BEGIN
      DELETE FROM incidents WHERE name=NEW.name AND workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding
      AND id IN (SELECT id FROM incidents WHERE name=NEW.name AND workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding
      ORDER BY id DESC LIMIT -1 OFFSET (SELECT capacity FROM incident_policy WHERE workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding)); END""")
    for b in policies:
        db.execute(
            "INSERT OR REPLACE INTO incident_policy VALUES(?,?,?,?,?,?,?,?)",
            (
                app["id"],
                pin,
                b["id"],
                b["input"],
                members[b["source"]],
                members[b["targets"][0]],
                json.dumps(b),
                b["incident"]["retention"],
            ),
        )


def exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_policy'"
    ).fetchone()


def set_ack(root, principal, workspace, binding, enabled):
    from .delivery import connect

    if type(enabled) is not bool or principal == "guest":
        raise ValueError("invalid acknowledgement grant")
    with closing(connect(root)) as db:
        db.execute("BEGIN IMMEDIATE")
        args = (principal, workspace, binding)
        if not exists(db):
            raise ValueError("no incident policy")
        if enabled:
            if not db.execute(
                """INSERT OR REPLACE INTO incident_ack_grants SELECT name,workspace,pin,binding
              FROM incident_authority WHERE name=? AND workspace=? AND binding=?""",
                args,
            ).rowcount:
                raise PermissionError("missing incident scope")
        else:
            db.execute(
                "DELETE FROM incident_ack_grants WHERE name=? AND workspace=? AND binding=?",
                args,
            )
        db.commit()


def transition(db, user, app, pin, source, version, stamp):
    from .observations import read

    if not exists(db):
        return
    for binding, raw in db.execute(
        "SELECT binding,definition FROM incident_policy WHERE workspace=? AND pin=? AND input=?",
        (app, pin, source),
    ):
        state = read(db, user, app, pin, json.loads(raw))["value"]
        key = (user, app, pin, binding)
        if state is True:
            db.execute(
                """INSERT INTO incidents(name,workspace,pin,binding,id,opened) SELECT ?,?,?,?,?,?
              WHERE NOT EXISTS(SELECT 1 FROM incidents WHERE name=? AND workspace=? AND pin=? AND binding=? AND recovered IS NULL)""",
                (*key, version, stamp, *key),
            )
        elif state is False:
            db.execute(
                """UPDATE incidents SET recovered=?,recovered_version=? WHERE name=? AND workspace=? AND pin=? AND binding=? AND recovered IS NULL""",
                (stamp, version, *key),
            )


def latest(db, key):
    row = db.execute(
        """SELECT id,opened,recovered,recovered_version,acknowledged FROM incidents
      WHERE name=? AND workspace=? AND pin=? AND binding=? ORDER BY id DESC LIMIT 1""",
        key,
    ).fetchone()
    if not row:
        return None
    ident, opened, recovered, revision, ack = row
    allowed = db.execute(
        "SELECT 1 FROM incident_ack_allowed WHERE name=? AND workspace=? AND pin=? AND binding=?",
        key,
    ).fetchone()
    return dict(
        id=ident,
        openedAtMs=opened,
        recoveredAtMs=recovered,
        recoveredVersion=revision,
        status="open" if recovered is None else "recovered",
        acknowledged=ack is not None,
        acknowledgedAtMs=ack,
        canAcknowledge=bool(allowed and ack is None),
    )


def acknowledge(db, user, data):
    from .observations import PublicationError

    if (
        not isinstance(data, dict)
        or set(data) != {"principal", "workspace", "pin", "binding", "id"}
        or type(data["id"]) is not int
        or data["id"] <= 0
        or not all(
            isinstance(data[k], str)
            for k in ("principal", "workspace", "pin", "binding")
        )
    ):
        raise PublicationError(400)
    db.execute("BEGIN IMMEDIATE")
    key = (user, data["workspace"], data["pin"], data["binding"])
    if (
        user != data["principal"]
        or not exists(db)
        or not db.execute(
            "SELECT 1 FROM incident_ack_allowed WHERE name=? AND workspace=? AND pin=? AND binding=?",
            key,
        ).fetchone()
    ):
        raise PublicationError(403)
    current = latest(db, key)
    if not current or current["id"] != data["id"]:
        raise PublicationError(409)
    if not current["acknowledged"]:
        db.execute(
            """UPDATE incidents SET acknowledged=unixepoch()*1000+CAST(substr(strftime('%f','now'),4,3) AS INTEGER) WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=?""",
            (*key, data["id"]),
        )
    result = latest(db, key)
    db.commit()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["grant", "revoke"])
    parser.add_argument("root", type=Path)
    for field in ("principal", "workspace", "binding"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    set_ack(
        args.root, args.principal, args.workspace, args.binding, args.action == "grant"
    )
