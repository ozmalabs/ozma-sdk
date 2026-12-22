# SPDX-License-Identifier: MIT
import json
import os
import sqlite3
import tempfile
import unittest

from ozma_sdk.maintenance_provider import _canonical
from ozma_sdk.provider_pack import export_increment, apply_increment


class ProviderPackTests(unittest.TestCase):
    def test_increment_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.sqlite")
            base = os.path.join(tmp, "base.sqlite")
            target = os.path.join(tmp, "target.sqlite")
            image = os.path.join(tmp, "evidence.ozro")
            installation = "a" * 64
            for path in (source, base, target):
                with sqlite3.connect(path) as db:
                    os.chmod(path, 0o600)
                    db.execute(
                        "CREATE TABLE replica_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)"
                    )
                    db.execute(
                        "CREATE TABLE replica_requests(id TEXT PRIMARY KEY,descriptor TEXT NOT NULL,receipt TEXT NOT NULL)"
                    )
                    db.executemany(
                        "INSERT INTO replica_metadata VALUES(?,?)",
                        [("installation", installation), ("remote_capacity", "10")],
                    )
            ident = "b" * 64
            descriptor = {
                "schema": "org.ozma.maintenance-operation/1",
                "operation": "record-service-request",
                "id": ident,
                "pin": "c" * 64,
                "job": 1,
                "provider": "remote-ledger",
                "evidence": "accepted",
            }
            receipt = {
                "schema": "org.ozma.maintenance-receipt/1",
                "id": ident,
                "provider": "remote-ledger",
                "status": "accepted",
                "reference": __import__("hashlib")
                .sha256(_canonical(descriptor).encode())
                .hexdigest(),
                "acceptedAtMs": 1,
            }
            with sqlite3.connect(source) as db:
                db.execute(
                    "INSERT INTO replica_requests VALUES(?,?,?)",
                    (ident, _canonical(descriptor), _canonical(receipt)),
                )
            pin = export_increment(source, image, base=base)
            apply_increment(image, pin, target)
            apply_increment(image, pin, target)
            with sqlite3.connect(target) as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM replica_requests").fetchone()[0], 1
                )


if __name__ == "__main__":
    unittest.main()
