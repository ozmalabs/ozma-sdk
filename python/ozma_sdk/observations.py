"""Latest or bounded SQLite observations and one publisher grant per pinned binding."""

import hashlib
import json
import time

from .delivery_intent import valid_amount
from .ozmads_quantity import observation


def provision(db, scope, digest, handle, ttl):
    m = scope.offer["measure"]
    if (
        scope.offer["type"] != "quantity"
        or m["provenance"] != "publisher"
        or "statistic" in m
    ):
        raise ValueError("binding does not accept published observations")
    db.execute("""CREATE TABLE IF NOT EXISTS observations(
        name TEXT, workspace TEXT, binding TEXT, pin TEXT, source_app TEXT, target_app TEXT,
        measure TEXT, digest TEXT UNIQUE, handle TEXT UNIQUE, expires INTEGER,
        version INTEGER DEFAULT 0, value TEXT, stamp INTEGER DEFAULT 0, quality TEXT,
        PRIMARY KEY(name,workspace,binding,pin))""")
    if m["retention"] != "latest":
        # The same trigger runs inside both hosts' publication transactions.
        db.execute("""CREATE TABLE IF NOT EXISTS observation_history(
          name TEXT, workspace TEXT, binding TEXT, pin TEXT, version INTEGER, stamp INTEGER, value TEXT,
          PRIMARY KEY(name,workspace,binding,pin,version)) WITHOUT ROWID""")
        db.execute("""CREATE TABLE IF NOT EXISTS observation_boundary(
          name TEXT,workspace TEXT,binding TEXT,pin TEXT,stamp INTEGER,
          PRIMARY KEY(name,workspace,binding,pin)) WITHOUT ROWID""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS remember_eviction AFTER DELETE ON observation_history BEGIN
          INSERT INTO observation_boundary VALUES(OLD.name,OLD.workspace,OLD.binding,OLD.pin,OLD.stamp)
          ON CONFLICT(name,workspace,binding,pin) DO UPDATE SET stamp=max(stamp,excluded.stamp); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS retain_observations AFTER UPDATE OF version ON observations
          WHEN json_type(NEW.measure,'$.retention')='integer' BEGIN
          INSERT INTO observation_history VALUES(NEW.name,NEW.workspace,NEW.binding,NEW.pin,NEW.version,NEW.stamp,NEW.value);
          DELETE FROM observation_history WHERE name=NEW.name AND workspace=NEW.workspace AND binding=NEW.binding
            AND pin=NEW.pin AND version<=NEW.version-json_extract(NEW.measure,'$.retention'); END""")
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
            """SELECT name,workspace,pin,measure,stamp,version,binding FROM observations o
        WHERE digest=? AND expires>unixepoch() AND 3=(SELECT count(*) FROM grants g JOIN apps a ON a.id=g.app
        WHERE g.name=o.name AND a.pin=o.pin AND g.capability=a.kind AND ((a.id=o.workspace AND a.kind='workspace')
        OR (a.id IN(o.source_app,o.target_app) AND a.kind='document')))""",
            (digest,),
        ).fetchone()
    )
    if not row:
        raise PublicationError(403)
    user, app, pin, raw, previous, version, binding = row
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
    from .incidents import transition

    transition(db, user, app, pin, binding, version + 1, sample["observedAtMs"])
    db.commit()
    return user, app, pin, version + 1


def aggregate(values, measure):
    """Exact scaled integers; ties round to the nearest even last digit."""
    numbers = [int(v.replace(".", "")) for v in values]
    op = measure["statistic"]
    if op in ("outside-count", "sustained-outside"):
        lower, upper = (
            int(measure["range"][k].replace(".", "")) for k in ("lower", "upper")
        )
        if op == "outside-count":
            return str(sum(not lower <= n <= upper for n in numbers))
        return all(n < lower for n in numbers) or all(n > upper for n in numbers)
    if op == "mean":
        total = sum(numbers)
        q, r = divmod(total, len(numbers))
        result = q + int(2 * r > len(numbers) or (2 * r == len(numbers) and q % 2))
    else:
        result = (min if op == "minimum" else max)(numbers)
    scale = measure["scale"]
    digits = str(abs(result)).zfill(scale + 1)
    return ("-" if result < 0 else "") + (
        digits[:-scale] + "." + digits[-scale:] if scale else digits
    )


def read(db, user, app, pin, binding):
    key = (user, app, binding.get("input", binding["id"]), pin)
    row = (
        available(db)
        and db.execute(
            "SELECT version,value,stamp,quality FROM observations WHERE name=? AND workspace=? AND binding=? AND pin=?",
            key,
        ).fetchone()
    )
    version, value, stamp, quality = row or (0, None, 0, None)
    metadata = (
        observation(binding["measure"], stamp, quality) if value is not None else None
    )
    if metadata and "input" in binding:
        m = binding["measure"]
        rows = list(
            db.execute(
                "SELECT value,stamp FROM observation_history WHERE name=? AND workspace=? AND binding=? AND pin=? ORDER BY version DESC LIMIT ?",
                (*key, m["retention"]),
            )
        )
        minimum = m["retention"]
        if "window" in m:
            w = m["window"]
            cutoff = time.time_ns() // 1000000 - w["durationMs"]
            minimum = w["minSamples"]
            if version > m["retention"]:
                lost = db.execute(
                    "SELECT stamp FROM observation_boundary WHERE name=? AND workspace=? AND binding=? AND pin=?",
                    key,
                ).fetchone()
                if not lost or lost[0] > cutoff:
                    rows = []
            rows = [r for r in rows if r[1] > cutoff]
            if rows and "maxGapMs" in w:
                stamps = [r[1] for r in rows] + [cutoff]
                if any(a - b > w["maxGapMs"] for a, b in zip(stamps, stamps[1:])):
                    rows = []
            if rows:
                first = rows[-1][1]
                metadata.update(
                    firstObservedAtMs=first,
                    sampleCount=len(rows),
                    expiresAtMs=min(metadata["expiresAtMs"], first + w["durationMs"]),
                )
        if len(rows) >= minimum:
            value = aggregate([r[0] for r in rows], m)
        else:
            metadata = None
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
