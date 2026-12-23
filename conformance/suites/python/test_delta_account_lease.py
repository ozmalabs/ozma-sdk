# SPDX-License-Identifier: MIT
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from ozma_sdk.delta_account_lease import AccountLeases


class AccountLeaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "accounts.db"
        self.now, self.account, self.stopped = 100, "alice", False
        self.host = self.open(initialize=True)

    def open(self, initialize=False):
        return AccountLeases(
            self.path,
            resources=["seat:0", "seat:1"],
            roles={"occupant": ["launch", "use"], "auditor": ["inspect"]},
            conflicts=[["occupant", "auditor"]],
            authenticate=lambda: self.account,
            may_manage=lambda _: True,
            stopped=lambda: self.stopped,
            clock=lambda: self.now,
            initialize=initialize,
        )

    def test_snapshot_grant_revoke_and_reopen_policy(self):
        self.assertEqual(
            set(self.host.snapshot()),
            {
                "kind",
                "scope",
                "revision",
                "observedAt",
                "resources",
                "roles",
                "conflicts",
                "leases",
            },
        )
        snapshot = self.host.grant("alice", "seat:0", "occupant", ttl_ms=10)
        lease = snapshot["leases"][0]
        self.assertEqual(
            (lease["generation"], lease["validFrom"], lease["expiresAt"]), (2, 100, 110)
        )
        self.assertEqual(self.open().snapshot()["leases"], [lease])
        with self.assertRaises(PermissionError):
            self.open(initialize=True)
        self.now = 110
        self.assertEqual(self.host.snapshot()["leases"], [])
        self.now = 111
        updated = self.host.grant("alice", "seat:0", "occupant")
        self.assertGreater(updated["revision"], snapshot["revision"])
        revoked = self.host.revoke("seat:0", updated["leases"][0]["generation"])
        self.assertEqual(revoked["leases"], [])
        with self.assertRaises(PermissionError):
            self.host.revoke("seat:0", updated["leases"][0]["generation"])

    def test_conflict_and_resource_exclusivity(self):
        self.host.grant("alice", "seat:0", "occupant")
        with self.assertRaises(PermissionError):
            self.host.grant("alice", "seat:1", "auditor")
        self.account = "bob"
        self.host.grant("bob", "seat:1", "auditor")
        with self.assertRaises(PermissionError):
            self.host.grant("bob", "seat:0", "auditor")

    def test_fence_stop_and_clock_rollback(self):
        lease = self.host.grant("alice", "seat:0", "occupant")["leases"][0]
        self.assertEqual(
            self.host.fenced(
                lease, "use", lambda generation, revision: (generation, revision)
            ),
            (2, 2),
        )
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "unknown", lambda *_: self.fail())
        self.stopped = True
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "use", lambda *_: self.fail())
        self.stopped = False
        self.now = 99
        with self.assertRaises(PermissionError):
            self.host.snapshot()

    def test_concurrent_exclusive_grants(self):
        def attempt(resource):
            try:
                return self.open().grant("alice", resource, "occupant")
            except PermissionError:
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ["seat:0", "seat:0"]))
        self.assertEqual(sum(x is not None for x in results), 1)

    def test_admin_reserves_one_seat_and_nonadmin_uses_it(self):
        self.host.may_manage = lambda actor: actor == "alice"
        lease = self.host.grant("X", "seat:0", "occupant")["leases"][0]
        self.assertIsNone(lease["expiresAt"])
        self.assertEqual(self.open().available(), ["seat:1"])
        self.host.grant("Y", "seat:1", "occupant", ttl_ms=10)
        out = self.path.with_suffix(".json")
        self.host.publish(out)
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(out.read_bytes()), self.host.snapshot())
        self.account = "X"
        with self.assertRaises(PermissionError):
            self.host.revoke("seat:0", lease["generation"])

        def effect(generation, revision):
            with (
                closing(sqlite3.connect(self.path, timeout=0)) as db,
                self.assertRaises(sqlite3.OperationalError),
            ):
                db.execute("BEGIN IMMEDIATE")
            return generation, revision

        self.assertEqual(self.host.fenced(lease, "use", effect), (2, 3))
        self.account = "alice"
        self.now = 110
        self.assertEqual(self.host.available(), ["seat:1"])
        self.host.revoke("seat:0", 2)
        self.host.grant("X", "seat:0", "occupant")
        self.account = "X"
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "use", lambda *_: self.fail())

    def test_last_check_expiry_and_clock_floor(self):
        lease = self.host.grant("alice", "seat:0", "occupant", ttl_ms=10)["leases"][0]
        self.host.clock = iter([109, 110]).__next__
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "use", lambda *_: self.fail())
        self.now = 109
        with self.assertRaises(PermissionError):
            self.open().snapshot()


if __name__ == "__main__":
    unittest.main()
