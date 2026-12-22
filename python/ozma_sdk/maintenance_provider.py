# SPDX-License-Identifier: MIT
"""Local, persistent maintenance-request receipt provider."""

import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path


_OPERATION_SCHEMA = "org.ozma.maintenance-operation/1"
_RECEIPT_SCHEMA = "org.ozma.maintenance-receipt/1"
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_DESCRIPTOR_KEYS = {"schema", "operation", "id", "pin", "job", "provider", "evidence"}


def _canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


class LocalLedger:
    """SQLite-backed, bounded store for accepted service-request receipts."""

    def __init__(self, path: Path, capacity: int):
        if type(capacity) is not int or not 1 <= capacity <= 1024:
            raise ValueError("capacity must be an integer in 1..1024")
        self.path = Path(path)
        self.capacity = capacity
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(
            self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
        )
        try:
            import stat

            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise PermissionError("private ledger required")
        finally:
            os.close(fd)
        with closing(sqlite3.connect(str(self.path), timeout=3)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS maintenance_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS maintenance_requests (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, receipt TEXT NOT NULL)"
            )
            if db.execute(
                "SELECT 1 FROM maintenance_metadata WHERE key='remote_capacity'"
            ).fetchone():
                raise ValueError("dedicated local ledger required")
            row = db.execute(
                "SELECT value FROM maintenance_metadata WHERE key='capacity'"
            ).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO maintenance_metadata(key,value) VALUES ('capacity',?)",
                    (str(capacity),),
                )
            elif row[0] != str(capacity):
                raise ValueError("ledger was opened with a different capacity")

    def capabilities(self):
        return {
            "schema": "org.ozma.maintenance-provider/1",
            "provider": "local-ledger",
            "operation": "record-service-request",
            "evidence": "accepted",
        }

    def lookup(self, operation_id, *, descriptor=None):
        if not isinstance(operation_id, str) or _HEX64.fullmatch(operation_id) is None:
            return None
        with closing(sqlite3.connect(str(self.path), timeout=30)) as db:
            row = db.execute(
                "SELECT receipt,descriptor FROM maintenance_requests WHERE id=?",
                (operation_id,),
            ).fetchone()
        if not row:
            return None
        if descriptor is not None and row[1] != _canonical(descriptor):
            raise ValueError("conflicting descriptor for operation id")
        receipt = json.loads(row[0])
        if (
            not isinstance(receipt, dict)
            or receipt.get("reference") != hashlib.sha256(row[1].encode()).hexdigest()
        ):
            raise ValueError("invalid ledger reference")
        return receipt

    def submit(self, descriptor):
        if (
            not isinstance(descriptor, dict)
            or set(descriptor) != _DESCRIPTOR_KEYS
            or descriptor.get("schema") != _OPERATION_SCHEMA
            or descriptor.get("operation") != "record-service-request"
            or not isinstance(descriptor.get("id"), str)
            or _HEX64.fullmatch(descriptor["id"]) is None
            or not isinstance(descriptor.get("pin"), str)
            or _HEX64.fullmatch(descriptor["pin"]) is None
            or type(descriptor.get("job")) is not int
            or descriptor["job"] <= 0
            or descriptor.get("provider") != "local-ledger"
            or descriptor.get("evidence") != "accepted"
        ):
            raise ValueError("unsupported maintenance operation descriptor")
        encoded = _canonical(descriptor)
        with closing(sqlite3.connect(str(self.path), timeout=30)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT descriptor,receipt FROM maintenance_requests WHERE id=?",
                (descriptor["id"],),
            ).fetchone()
            if row is not None:
                if row[0] != encoded:
                    raise ValueError("conflicting descriptor for operation id")
                return json.loads(row[1])
            count = db.execute("SELECT COUNT(*) FROM maintenance_requests").fetchone()[
                0
            ]
            if count >= self.capacity:
                raise OverflowError("maintenance ledger capacity reached")
            receipt = {
                "schema": _RECEIPT_SCHEMA,
                "id": descriptor["id"],
                "provider": "local-ledger",
                "status": "accepted",
                "reference": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                "acceptedAtMs": time.time_ns() // 1_000_000,
            }
            db.execute(
                "INSERT INTO maintenance_requests(id,descriptor,receipt) VALUES (?,?,?)",
                (descriptor["id"], encoded, _canonical(receipt)),
            )
        return receipt
