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
    if any("response" in b["incident"] for b in policies):
        _configure_register(db)
    if any("queue" in b["incident"].get("response", {}) for b in policies):
        _configure_queue(db)
    if any(
        "dispatch" in b["incident"].get("response", {}).get("queue", {})
        for b in policies
    ):
        from .maintenance_dispatch import configure as configure_dispatch

        configure_dispatch(db)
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


def _configure_register(db):
    # Both delivery hosts insert into incidents inside the publication transaction.
    # A null timestamp records a withheld decision, never a pending retry.
    db.execute("""CREATE TABLE IF NOT EXISTS incident_response_grants(
      name TEXT, workspace TEXT, pin TEXT, binding TEXT,
      PRIMARY KEY(name,workspace,pin,binding)) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS maintenance_register(
      name TEXT, workspace TEXT, pin TEXT, binding TEXT, id INTEGER, requested INTEGER,
      PRIMARY KEY(name,workspace,pin,binding,id)) WITHOUT ROWID""")
    db.execute("""CREATE VIEW IF NOT EXISTS maintenance_scope AS
      SELECT name,workspace,pin,binding FROM incident_authority JOIN incident_policy
      USING(workspace,pin,binding)
      WHERE json_extract(definition,'$.incident.response.provider')='local-register'
      AND json_extract(definition,'$.incident.response.operation')='request-maintenance'
      AND json_extract(definition,'$.incident.response.on')='open'
      AND json_extract(definition,'$.incident.response.schema')='org.ozma.incident-response/1' """)
    for event in ("DELETE", "UPDATE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS withdraw_response_{event} AFTER {event} ON grants BEGIN
          DELETE FROM incident_response_grants WHERE name=OLD.name AND EXISTS(
          SELECT 1 FROM incident_policy p WHERE p.workspace=incident_response_grants.workspace AND p.pin=incident_response_grants.pin
          AND p.binding=incident_response_grants.binding AND OLD.app IN(p.workspace,p.source_app,p.target_app)); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS register_maintenance AFTER INSERT ON incidents
      WHEN EXISTS(SELECT 1 FROM incident_policy WHERE workspace=NEW.workspace AND pin=NEW.pin
        AND binding=NEW.binding AND json_type(definition,'$.incident.response')='object') BEGIN
      INSERT INTO maintenance_register VALUES(NEW.name,NEW.workspace,NEW.pin,NEW.binding,NEW.id,
        CASE WHEN EXISTS(SELECT 1 FROM incident_response_grants JOIN maintenance_scope USING(name,workspace,pin,binding)
          WHERE name=NEW.name AND workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding)
        THEN unixepoch()*1000+CAST(substr(strftime('%f','now'),4,3) AS INTEGER) END); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS prune_maintenance AFTER DELETE ON incidents BEGIN
      DELETE FROM maintenance_register WHERE name=OLD.name AND workspace=OLD.workspace AND pin=OLD.pin
      AND binding=OLD.binding AND id=OLD.id; END""")


def _configure_queue(db):
    db.execute("""CREATE TABLE IF NOT EXISTS maintenance_jobs(
      name TEXT,workspace TEXT,pin TEXT,binding TEXT,id INTEGER,created INTEGER,
      state TEXT,attempt INTEGER,token TEXT,deadline INTEGER,available INTEGER,finished INTEGER,
      PRIMARY KEY(name,workspace,pin,binding,id)) WITHOUT ROWID""")
    db.execute("""CREATE VIEW IF NOT EXISTS maintenance_limits AS
      SELECT workspace,pin,binding,
        json_extract(definition,'$.incident.response.queue.capacity') AS capacity,
        json_extract(definition,'$.incident.response.queue.leaseMs') AS lease_ms,
        json_extract(definition,'$.incident.response.queue.maxAttempts') AS max_attempts,
        json_extract(definition,'$.incident.response.queue.retryMs') AS retry_ms
      FROM incident_policy WHERE json_extract(definition,'$.incident.response.queue.schema')='org.ozma.maintenance-queue/1' """)
    db.execute("""CREATE VIEW IF NOT EXISTS maintenance_allowed AS
      SELECT name,workspace,pin,binding,lease_ms,max_attempts,retry_ms FROM maintenance_scope
      JOIN incident_response_grants USING(name,workspace,pin,binding)
      JOIN maintenance_limits USING(workspace,pin,binding)""")
    # Preserve every unresolved job, even if its originating incident is evicted.
    # A full queue must not stop observation ingestion or lose the register entry.
    scope = "name=NEW.name AND workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding"
    count = f"(SELECT count(*) FROM maintenance_jobs WHERE {scope})"
    capacity = "(SELECT capacity FROM maintenance_limits WHERE workspace=NEW.workspace AND pin=NEW.pin AND binding=NEW.binding)"
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='enqueue_maintenance_v2'"
    ).fetchone():
        db.execute("DROP TRIGGER IF EXISTS enqueue_maintenance")
    db.execute(f"""CREATE TRIGGER IF NOT EXISTS enqueue_maintenance_v2 AFTER INSERT ON maintenance_register
      WHEN NEW.requested IS NOT NULL AND {capacity} IS NOT NULL BEGIN
      DELETE FROM maintenance_jobs WHERE {scope} AND {count}>={capacity} AND id=(
        SELECT min(id) FROM maintenance_jobs WHERE {scope} AND state IN ('completed','failed','cancelled'));
      INSERT INTO maintenance_jobs(name,workspace,pin,binding,id,created,state,attempt,available)
        SELECT NEW.name,NEW.workspace,NEW.pin,NEW.binding,NEW.id,NEW.requested,'pending',0,NEW.requested
        WHERE {count}<{capacity}; END""")
    db.execute("""CREATE VIEW IF NOT EXISTS maintenance_progress AS
      SELECT r.name,r.workspace,r.pin,r.binding,r.id,
        CASE WHEN j.state='running' AND j.deadline<=unixepoch()*1000+CAST(substr(strftime('%f','now'),4,3) AS INTEGER)
          THEN 'unknown' ELSE coalesce(j.state,'full') END AS state,
        coalesce(j.attempt,0) AS attempt,j.finished FROM maintenance_register r
        JOIN maintenance_limits USING(workspace,pin,binding)
        LEFT JOIN maintenance_jobs j USING(name,workspace,pin,binding,id)
        WHERE r.requested IS NOT NULL""")


def has_register(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='maintenance_register'"
    ).fetchone()


def set_response(root, principal, workspace, binding, enabled):
    from .delivery import connect

    if type(enabled) is not bool or principal == "guest":
        raise ValueError("invalid response grant")
    with closing(connect(root)) as db:
        db.execute("BEGIN IMMEDIATE")
        if not has_register(db):
            raise ValueError("no maintenance policy")
        args = (principal, workspace, binding)
        if enabled:
            if not db.execute(
                """INSERT OR REPLACE INTO incident_response_grants SELECT name,workspace,pin,binding
              FROM maintenance_scope WHERE name=? AND workspace=? AND binding=?""",
                args,
            ).rowcount:
                raise PermissionError("missing maintenance scope")
        else:
            db.execute(
                "DELETE FROM incident_response_grants WHERE name=? AND workspace=? AND binding=?",
                args,
            )
        db.commit()


def requests(root, principal, workspace, binding):
    """Operator view of retained requests under the current authorized pin."""
    from .delivery import connect

    with closing(connect(root)) as db:
        if not has_register(db):
            return []
        return [
            dict(
                principal=principal,
                workspace=workspace,
                binding=binding,
                pin=pin,
                id=ident,
                requestedAtMs=stamp,
            )
            for pin, ident, stamp in db.execute(
                """SELECT pin,id,requested FROM maintenance_register
          JOIN maintenance_scope USING(name,workspace,pin,binding) WHERE name=? AND workspace=? AND binding=?
          AND requested IS NOT NULL ORDER BY id DESC""",
                (principal, workspace, binding),
            )
        ]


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
    result = dict(
        id=ident,
        openedAtMs=opened,
        recoveredAtMs=recovered,
        recoveredVersion=revision,
        status="open" if recovered is None else "recovered",
        acknowledged=ack is not None,
        acknowledgedAtMs=ack,
        canAcknowledge=bool(allowed and ack is None),
    )
    if has_register(db):
        receipt = db.execute(
            "SELECT requested FROM maintenance_register WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=?",
            (*key, ident),
        ).fetchone()
        if receipt:
            result["maintenance"] = (
                dict(status="withheld")
                if receipt[0] is None
                else dict(status="requested", id=ident, requestedAtMs=receipt[0])
            )
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='maintenance_jobs'"
    ).fetchone():
        progress = db.execute(
            "SELECT state,attempt,finished FROM maintenance_progress WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=?",
            (*key, ident),
        ).fetchone()
        if progress:
            result["job"] = dict(
                state=progress[0], attempt=progress[1], finishedAtMs=progress[2]
            )
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='dispatch_grants'"
            ).fetchone():
                from .maintenance_dispatch import details

                result["job"].update(details(db, (*key, ident)))
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='dispatch_grants'"
        ).fetchone():
            history = [
                dict(
                    id=i,
                    state=s,
                    attempt=a,
                    revision=r,
                    receipt=json.loads(e) if e else None,
                    canControl=True,
                )
                for i, s, a, r, e in db.execute(
                    """SELECT id,state,attempt,revision,receipt FROM maintenance_jobs JOIN dispatch_info USING(name,workspace,pin,binding,id) WHERE name=? AND workspace=? AND pin=? AND binding=? AND can_control AND id<>? ORDER BY id DESC LIMIT 256""",
                    (*key, ident),
                )
            ]
            if history:
                result["retainedJobs"] = history
    return result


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
    parser.add_argument(
        "action",
        choices=["grant", "revoke", "grant-response", "revoke-response", "requests"],
    )
    parser.add_argument("root", type=Path)
    for field in ("principal", "workspace", "binding"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    scope = (args.root, args.principal, args.workspace, args.binding)
    if args.action == "requests":
        print(json.dumps(requests(*scope)))
    elif args.action.endswith("-response"):
        set_response(*scope, args.action == "grant-response")
    else:
        set_ack(*scope, args.action == "grant")
