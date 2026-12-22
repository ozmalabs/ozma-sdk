"""Create an offline, credential-free copy of a provider's durable decisions."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from .maintenance_provider import _canonical, _HEX64, _DESCRIPTOR_KEYS
from .maintenance_dispatch import _valid
from .remote_provider import cancelled
from .provider_service import _private_path


def replicate(source, destination):
    src, dst = Path(source).absolute(), Path(destination).absolute()
    if not src.is_file() or (dst.exists() and src.samefile(dst)):
        raise ValueError("distinct source and destination required")
    with closing(
        sqlite3.connect(_private_path(src).as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key,value FROM maintenance_metadata LIMIT 3"))
        if (
            set(meta) != {"installation", "remote_capacity"}
            or not _HEX64.fullmatch(meta["installation"])
            or not 1 <= int(meta["remote_capacity"]) <= 1024
        ):
            raise ValueError("invalid provider metadata")
        rows = db.execute(
            "SELECT id,descriptor,receipt FROM maintenance_requests LIMIT 1025"
        ).fetchall()
        if len(rows) > int(meta["remote_capacity"]):
            raise ValueError("ledger exceeds capacity")
    incoming = {}
    for ident, encoded, raw in rows:
        d, r = json.loads(encoded), json.loads(raw)
        if not (
            isinstance(d, dict)
            and set(d) == _DESCRIPTOR_KEYS
            and d["schema"] == "org.ozma.maintenance-operation/1"
            and d["provider"] == "remote-ledger"
            and d["operation"] == "record-service-request"
            and d["evidence"] == "accepted"
            and d["id"] == ident
            and _HEX64.fullmatch(ident)
            and _HEX64.fullmatch(d["pin"])
            and type(d["job"]) is int
            and d["job"] > 0
            and _canonical(d) == encoded
            and _canonical(r) == raw
            and (_valid(r, d) or cancelled(r, d))
            and r["reference"] == hashlib.sha256(encoded.encode()).hexdigest()
        ):
            raise ValueError("invalid provider decision")
        incoming[ident] = (encoded, raw)
    with closing(sqlite3.connect(_private_path(dst))) as db, db:
        db.execute("BEGIN IMMEDIATE")
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if tables and tables != {"replica_metadata", "replica_requests"}:
            raise ValueError("dedicated replica required")
        db.execute(
            "CREATE TABLE IF NOT EXISTS replica_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS replica_requests(id TEXT PRIMARY KEY,descriptor TEXT NOT NULL,receipt TEXT NOT NULL)"
        )
        if (
            tables
            and dict(db.execute("SELECT key,value FROM replica_metadata")) != meta
        ):
            raise ValueError("different provider installation")
        db.executemany(
            "INSERT OR IGNORE INTO replica_metadata VALUES(?,?)", meta.items()
        )
        for ident, d, r in db.execute(
            "SELECT id,descriptor,receipt FROM replica_requests"
        ):
            if incoming.get(ident) != (d, r):
                raise ValueError("missing or changed decision")
        added = db.executemany(
            "INSERT OR IGNORE INTO replica_requests VALUES(?,?,?)", rows
        ).rowcount
    return dict(installation=meta["installation"], total=len(rows), added=added)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source")
    p.add_argument("destination")
    args = p.parse_args()
    print(json.dumps(replicate(args.source, args.destination)))
