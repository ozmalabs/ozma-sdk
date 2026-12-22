"""One SQLite observation and one publisher grant per pinned binding."""

import hashlib
import json

from .delivery_intent import valid_amount
from .ozmads_quantity import observation


def provision(db, scope, digest, handle, ttl):
    m = scope.offer["measure"]
    if scope.offer["type"] != "quantity" or m["provenance"] != "publisher":
        raise ValueError("binding does not accept published observations")
    db.execute("""CREATE TABLE IF NOT EXISTS observations(
        name TEXT, workspace TEXT, binding TEXT, pin TEXT, source_app TEXT, target_app TEXT,
        measure TEXT, digest TEXT UNIQUE, handle TEXT UNIQUE, expires INTEGER,
        version INTEGER DEFAULT 0, value TEXT, stamp INTEGER DEFAULT 0, quality TEXT,
        PRIMARY KEY(name,workspace,binding,pin))""")
    for event in ("DELETE", "UPDATE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS revoke_observation_{event}
            AFTER {event} ON grants BEGIN UPDATE observations SET digest=NULL,handle=NULL,expires=0
            WHERE name=OLD.name AND OLD.app IN (workspace,source_app,target_app); END""")
    changed = db.execute(
        """INSERT INTO observations(name,workspace,binding,pin,source_app,target_app,measure,digest,handle,expires)
        VALUES(?,?,?,?,?,?,?,?,?,unixepoch()+?) ON CONFLICT(name,workspace,binding,pin) DO UPDATE SET
        digest=excluded.digest,handle=excluded.handle,expires=excluded.expires WHERE observations.expires<=unixepoch()""",
        (
            scope.principal,
            scope.workspace,
            scope.binding,
            scope.pin,
            scope._members[scope.offer["source"]],
            scope._members[scope.surface],
            json.dumps(m),
            digest,
            handle,
            ttl,
        ),
    )
    if not changed.rowcount:
        raise ValueError("revoke the current publisher before rotating")


def available(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observations'"
    ).fetchone()


class PublicationError(Exception):
    """HTTP status for a rejected publication; the caller rolls back."""


def publish(db, token, sample):

    digest = hashlib.sha256(token.encode()).hexdigest()
    db.execute("BEGIN IMMEDIATE")
    row = (
        available(db)
        and db.execute(
            """SELECT name,workspace,pin,measure,stamp,version FROM observations o
        WHERE digest=? AND expires>unixepoch() AND 3=(SELECT count(*) FROM grants g JOIN apps a ON a.id=g.app
        WHERE g.name=o.name AND a.pin=o.pin AND g.capability=a.kind AND ((a.id=o.workspace AND a.kind='workspace')
        OR (a.id IN(o.source_app,o.target_app) AND a.kind='document')))""",
            (digest,),
        ).fetchone()
    )
    if not row:
        raise PublicationError(403)
    user, app, pin, raw, previous, version = row
    m = json.loads(raw)
    if (
        not isinstance(sample, dict)
        or set(sample) != {"publisher", "observedAtMs", "quality", "value"}
        or sample["publisher"] != m["publisher"]
        or not valid_amount(sample["value"], m)
        or not observation(m, sample["observedAtMs"], sample["quality"])
    ):
        raise PublicationError(400)
    if sample["observedAtMs"] <= previous:
        raise PublicationError(409)
    db.execute(
        "UPDATE observations SET value=?,stamp=?,quality=?,version=version+1 WHERE digest=?",
        (sample["value"], sample["observedAtMs"], sample["quality"], digest),
    )
    db.commit()
    return user, app, pin, version + 1


def read(db, user, app, pin, binding):
    row = (
        available(db)
        and db.execute(
            "SELECT version,value,stamp,quality FROM observations WHERE name=? AND workspace=? AND binding=? AND pin=?",
            (user, app, binding["id"], pin),
        ).fetchone()
    )
    version, value, stamp, quality = row or (0, None, 0, None)
    metadata = (
        observation(binding["measure"], stamp, quality) if value is not None else None
    )
    return dict(
        id=binding["id"],
        label=binding["label"],
        source=binding["source"],
        type="quantity",
        measure=binding["measure"],
        provider="publisher",
        version=version,
        value=value if metadata else None,
        **(metadata or {}),
    )
