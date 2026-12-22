"""Offline, operator-authorized handoff. Both private ledger files must be mounted."""

import argparse
import hashlib
import json
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from .provider_service import _private_path, _initialize
from .provider_pack import _snapshot
from .maintenance_provider import _canonical
from .provider_replica import replicate


def _open(path):
    return sqlite3.connect(_private_path(path), timeout=3)


def _events(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS provider_handoff(direction TEXT PRIMARY KEY, evidence TEXT NOT NULL)"
    )


def _event(db, direction):
    row = db.execute(
        "SELECT evidence FROM provider_handoff WHERE direction=?", (direction,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def prepare(target):
    """Allocate an empty destination incapable of accepting credentials until activated."""
    target = Path(target)
    target.touch(mode=0o600, exist_ok=False)
    _initialize(target)
    with closing(_open(target)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _events(db)
        nonce = secrets.token_hex(32)
        db.execute(
            "INSERT INTO provider_handoff VALUES('prepared',?)", (_canonical(nonce),)
        )
        db.execute(
            "CREATE TRIGGER block_unactivated BEFORE INSERT ON provider_credentials BEGIN SELECT RAISE(ABORT,'unactivated target'); END"
        )
    return nonce


def transfer(source, target, replica, expected, nonce):
    """Retire the source before copying. Retries require the original prepared target."""
    if not all(Path(p).is_file() for p in [source, target]) or Path(source).samefile(
        target
    ):
        raise ValueError("distinct mounted ledgers required")
    with closing(_open(target)) as dst, dst:
        dst.execute("BEGIN IMMEDIATE")
        if _event(dst, "prepared") != nonce or not nonce:
            raise ValueError("wrong target")
        active = _event(dst, "activated")
        if not active and (
            dst.execute("SELECT count(*) FROM maintenance_requests").fetchone()[0]
            or dst.execute("SELECT count(*) FROM provider_credentials").fetchone()[0]
        ):
            raise ValueError("nonempty target")
        with closing(_open(source)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name IN ('provider_owner','provider_quorum')"
            ).fetchone():
                raise ValueError("use authority recovery")
            _events(db)
            meta = dict(db.execute("SELECT key,value FROM maintenance_metadata"))
            if meta.get("installation") != expected or not meta.get("remote_capacity"):
                raise ValueError("wrong source")
            retired = _event(db, "retired")
            if retired and retired["target"] != nonce:
                raise ValueError("already transferred")
            if active:
                if retired != active:
                    raise ValueError("handoff conflict")
                return active
            rows = {
                i: [d, r]
                for i, d, r in db.execute(
                    "SELECT id,descriptor,receipt FROM maintenance_requests LIMIT 1025"
                )
            }
            if len(rows) > int(meta["remote_capacity"]):
                raise ValueError("invalid ledger")
            identity = Path(target).stat()
            evidence = dict(
                schema="org.ozma.provider-transfer/1",
                installation=expected,
                target=nonce,
                device=identity.st_dev,
                inode=identity.st_ino,
                count=len(rows),
                digest=hashlib.sha256(_canonical(rows).encode()).hexdigest(),
            )
            if retired and retired != evidence:
                raise ValueError("source changed")
            if not retired:
                db.execute(
                    "INSERT INTO provider_handoff VALUES('retired',?)",
                    (_canonical(evidence),),
                )
                db.execute("DELETE FROM provider_credentials")
                for table in ("provider_credentials", "maintenance_requests"):
                    db.execute(
                        f"CREATE TRIGGER retired_{table} BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'retired installation'); END"
                    )
        # Commit the fence separately. Failure from here leaves zero active owners.
        replicate(source, replica)
        copied, records, _ = _snapshot(replica)
        if copied != meta or rows != records:
            raise ValueError("incomplete replica")
        dst.execute("DELETE FROM maintenance_metadata")
        dst.executemany("INSERT INTO maintenance_metadata VALUES(?,?)", meta.items())
        dst.executemany(
            "INSERT INTO maintenance_requests VALUES(?,?,?)",
            [(k, *v) for k, v in records.items()],
        )
        dst.execute(
            "INSERT INTO provider_handoff VALUES('activated',?)",
            (_canonical(evidence),),
        )
        dst.execute("DROP TRIGGER block_unactivated")
    return evidence


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("target")
    move = sub.add_parser("move")
    for key in ("source", "target", "replica", "installation", "nonce"):
        move.add_argument(key)
    a = p.parse_args()
    print(
        json.dumps(
            dict(target=prepare(a.target))
            if a.op == "prepare"
            else transfer(a.source, a.target, a.replica, a.installation, a.nonce)
        )
    )
