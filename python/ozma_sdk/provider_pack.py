"""Pinned, credential-free provider replica increments."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .maintenance_provider import _canonical, _HEX64, _DESCRIPTOR_KEYS
from .maintenance_dispatch import _valid
from .remote_provider import cancelled
from .ozmapack import Package
from .ozmapack_ro import Image, export
from .delta_difference import difference, apply_difference
from .provider_service import _private_path

SCHEMA = "org.ozma.provider-evidence/1"
MAX = 1024


def _snapshot(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("replica file required")
    with closing(
        sqlite3.connect(_private_path(path).absolute().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key,value FROM replica_metadata"))
        if (
            set(meta) != {"installation", "remote_capacity"}
            or not _HEX64.fullmatch(meta["installation"])
            or not 1 <= int(meta["remote_capacity"]) <= MAX
        ):
            raise ValueError("invalid provider metadata")
        rows = db.execute(
            "SELECT id,descriptor,receipt FROM replica_requests ORDER BY id LIMIT 1025"
        ).fetchall()
    if len(rows) > int(meta["remote_capacity"]):
        raise ValueError("ledger exceeds capacity")
    records = {}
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
        records[ident] = [encoded, raw]
    digest = lambda value: hashlib.sha256(_canonical(value).encode()).hexdigest()
    return meta, records, digest


def export_increment(replica, image, *, base=None):
    meta, records, digest = _snapshot(replica)
    before = {}
    if base is not None:
        base_meta, before, _ = _snapshot(base)
        if base_meta["installation"] != meta["installation"] or base_meta != meta:
            raise ValueError("different provider installation")
        if not before.keys() <= records.keys() or any(
            records[k] != v for k, v in before.items()
        ):
            raise ValueError("replica is not an append-only extension")
    evidence = {
        "schema": SCHEMA,
        "metadata": meta,
        "before": digest(before),
        "after": digest(records),
        "edits": difference(before, records),
    }
    target = Path(image)
    with (
        tempfile.TemporaryDirectory(dir=target.parent) as tmp,
        Package.create(Path(tmp) / "provider") as pack,
    ):
        with pack.workspace(expected=pack.head) as w:
            w.put("provider-evidence", _canonical(evidence).encode(), kind=SCHEMA)
        staged = Path(tmp) / "out.ozro"
        pin = export(pack, staged, expected=pack.head)["pin"]
        staged.chmod(0o600)
        os.link(staged, target)
    return pin


def apply_increment(image, pin, destination):
    if not re.fullmatch(r"[0-9a-f]{64}", pin):
        raise ValueError("invalid provider pin")
    with Image(image, pin=pin) as pack:
        pack.verify()
        r = pack.resolve("provider-evidence")
        if r.kind != SCHEMA or r.size > 4 * 1024 * 1024:
            raise ValueError("invalid provider evidence")
        evidence = json.loads(r.read(0, r.size))
    if (
        not isinstance(evidence, dict)
        or set(evidence) != {"schema", "metadata", "before", "after", "edits"}
        or evidence["schema"] != SCHEMA
    ):
        raise ValueError("invalid provider evidence")
    digest = lambda value: hashlib.sha256(_canonical(value).encode()).hexdigest()
    meta = evidence["metadata"]
    edits = evidence["edits"]
    if (
        not isinstance(meta, dict)
        or set(meta) != {"installation", "remote_capacity"}
        or not isinstance(meta["installation"], str)
        or not _HEX64.fullmatch(meta["installation"])
        or not isinstance(meta["remote_capacity"], str)
        or not 1 <= int(meta["remote_capacity"]) <= MAX
        or not isinstance(edits, list)
        or len(edits) > MAX
        or not all(
            isinstance(e, dict)
            and e.get("before") == []
            and isinstance(e.get("path"), list)
            and len(e["path"]) == 1
            and isinstance(e.get("after"), list)
            and len(e["after"]) == 1
            for e in edits
        )
    ):
        raise ValueError("invalid provider evidence records")
    incoming = apply_difference({}, edits)
    # Validate all rows through the same semantics as provider_replica.
    for ident, (encoded, raw) in incoming.items():
        d, receipt = json.loads(encoded), json.loads(raw)
        if not (
            d["id"] == ident
            and set(d) == _DESCRIPTOR_KEYS
            and d["schema"] == "org.ozma.maintenance-operation/1"
            and d["provider"] == "remote-ledger"
            and d["operation"] == "record-service-request"
            and d["evidence"] == "accepted"
            and _HEX64.fullmatch(ident)
            and _HEX64.fullmatch(d["pin"])
            and type(d["job"]) is int
            and d["job"] > 0
            and _canonical(d) == encoded
            and _canonical(receipt) == raw
            and (_valid(receipt, d) or cancelled(receipt, d))
            and receipt["reference"] == hashlib.sha256(encoded.encode()).hexdigest()
        ):
            raise ValueError("invalid provider decision")
    dest = _private_path(Path(destination))
    with closing(sqlite3.connect(dest)) as db, db:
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
        current_meta = dict(db.execute("SELECT key,value FROM replica_metadata"))
        if current_meta and current_meta != evidence["metadata"]:
            raise ValueError("different provider installation")
        current = {
            i: [d, r]
            for i, d, r in db.execute(
                "SELECT id,descriptor,receipt FROM replica_requests ORDER BY id"
            )
        }
        if digest(current) not in (evidence["before"], evidence["after"]):
            raise ValueError("replica base mismatch")
        if digest(current) == evidence["after"]:
            if (
                any(current.get(k) != v for k, v in incoming.items())
                or digest({k: v for k, v in current.items() if k not in incoming})
                != evidence["before"]
            ):
                raise ValueError("invalid replay")
        elif digest(apply_difference(current, edits)) != evidence["after"]:
            raise ValueError("invalid result")
        if len(current.keys() | incoming.keys()) > int(meta["remote_capacity"]):
            raise ValueError("over capacity")
        if not current_meta:
            db.executemany(
                "INSERT INTO replica_metadata VALUES(?,?)", evidence["metadata"].items()
            )
        db.executemany(
            "INSERT OR IGNORE INTO replica_requests VALUES(?,?,?)",
            [(k, *v) for k, v in incoming.items()],
        )
    return evidence["after"]


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("replica")
    ex.add_argument("image")
    ex.add_argument("--base")
    ap = sub.add_parser("apply")
    ap.add_argument("image")
    ap.add_argument("pin")
    ap.add_argument("destination")
    a = p.parse_args()
    if a.command == "export":
        print(json.dumps({"pin": export_increment(a.replica, a.image, base=a.base)}))
    else:
        apply_increment(a.image, a.pin, a.destination)


if __name__ == "__main__":
    main()
