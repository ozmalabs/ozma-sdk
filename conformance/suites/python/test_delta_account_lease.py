# SPDX-License-Identifier: MIT
import json
import sqlite3
import tempfile
import threading
import time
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

    def open(self, initialize=False, *, actor=None, manage=True):
        return AccountLeases(
            self.path,
            resources=["seat:0", "seat:1"],
            roles={"occupant": ["launch", "use"], "auditor": ["inspect"]},
            conflicts=[["occupant", "auditor"]],
            authenticate=lambda: self.account if actor is None else actor,
            may_manage=lambda _: manage,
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

    def test_renew_crossing_expiry_retains_clock_floor(self):
        lease = self.host.grant("alice", "seat:0", "occupant", ttl_ms=10)["leases"][0]
        self.host.clock = iter([109, 110]).__next__
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=100)
        self.now = 109
        with self.assertRaises(PermissionError):
            self.open().snapshot()
        self.now = 110
        self.assertEqual(self.open().available(), ["seat:0", "seat:1"])

    def test_renew_active_temporary_preserves_generation_and_start(self):
        original = self.host.grant("alice", "seat:0", "occupant", ttl_ms=10)["leases"][
            0
        ]
        self.now = 105
        renewed = self.host.renew("seat:0", original["generation"], ttl_ms=10)
        lease = renewed["leases"][0]
        self.assertEqual(renewed["revision"], 3)
        self.assertEqual(lease["generation"], original["generation"])
        self.assertEqual(lease["validFrom"], original["validFrom"])
        self.assertEqual(lease["expiresAt"], 115)
        self.assertEqual(self.host.fenced(lease, "use", lambda g, r: (g, r)), (2, 3))

    def test_renew_refuses_expired_permanent_nonextension_and_stale_generation(self):
        lease = self.host.grant("alice", "seat:0", "occupant", ttl_ms=10)["leases"][0]
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=5)
        self.now = 110
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=50)
        self.now = 111
        replacement = self.host.grant("alice", "seat:0", "occupant")["leases"][0]
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=50)
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", replacement["generation"], ttl_ms=50)

    def test_renew_revalidates_authorization_stop_and_clock(self):
        lease = self.host.grant("alice", "seat:0", "occupant", ttl_ms=20)["leases"][0]
        self.host.may_manage = lambda _: False
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=30)
        self.host.may_manage = lambda _: True
        self.stopped = True
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=30)
        self.stopped = False
        self.host.clock = iter([100, 99]).__next__
        with self.assertRaises(PermissionError):
            self.host.renew("seat:0", lease["generation"], ttl_ms=30)
        self.host.clock = lambda: self.now
        self.assertEqual(self.host.snapshot()["leases"][0], lease)

    def test_renew_auto_publishes_and_stale_receipt_is_fenced(self):
        output = self.path.parent / "renew.json"
        dbpath = self.path.parent / "renew.db"
        host = AccountLeases(
            dbpath,
            resources=["seat"],
            roles={"occupant": ["use"]},
            authenticate=lambda: self.account,
            may_manage=lambda _: True,
            stopped=lambda: self.stopped,
            clock=lambda: self.now,
            publication_path=output,
            initialize=True,
        )
        old = host.grant("alice", "seat", "occupant", ttl_ms=20)["leases"][0]
        self.now = 105
        renewed = host.renew("seat", old["generation"], ttl_ms=30)
        self.assertEqual(json.loads(output.read_bytes()), renewed)
        with self.assertRaises(PermissionError):
            host.fenced(old, "use", lambda *_: self.fail("stale receipt accepted"))
        host.close()

    def test_concurrent_exclusive_grants(self):
        def attempt(resource):
            try:
                return self.open().grant("alice", resource, "occupant")
            except PermissionError:
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ["seat:0", "seat:0"]))
        self.assertEqual(sum(x is not None for x in results), 1)

    def test_racing_admin_renewal_and_exact_generation_revocation(self):
        permanent = self.host.grant("carol", "seat:1", "occupant")["leases"][0]
        self.assertIsNone(permanent["expiresAt"])
        # Each handle opens a fresh SQLite connection for every operation, so
        # the two administrators race through distinct connections. Renewal
        # preserves the generation, so the exact-generation revocation must
        # win either way: if it runs first the renewal sees no row; if the
        # renewal runs first the revocation still matches the generation.
        renewer = self.open(actor="renew-admin")
        revoker = self.open(actor="revoke-admin")
        temporary_holder = self.open(actor="bob", manage=False)
        permanent_holder = self.open(actor="carol", manage=False)
        self.now = 105
        for _ in range(5):
            temporary = self.host.grant("bob", "seat:0", "occupant", ttl_ms=10)[
                "leases"
            ][0]
            self.assertEqual(temporary["expiresAt"], 115)
            barrier = threading.Barrier(2, timeout=10)
            outcomes = {}

            def race(label, operation, barrier=barrier, outcomes=outcomes):
                try:
                    barrier.wait()
                    outcomes[label] = ("ok", operation())
                except Exception as error:  # noqa: BLE001 - asserted below
                    outcomes[label] = ("error", error)

            threads = [
                threading.Thread(
                    target=race,
                    args=(
                        "renew",
                        lambda temporary=temporary: renewer.renew(
                            "seat:0", temporary["generation"], ttl_ms=100
                        ),
                    ),
                    daemon=True,
                ),
                threading.Thread(
                    target=race,
                    args=(
                        "revoke",
                        lambda temporary=temporary: revoker.revoke(
                            "seat:0", temporary["generation"]
                        ),
                    ),
                    daemon=True,
                ),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
                self.assertFalse(
                    thread.is_alive(), "racing administrator did not finish"
                )
            self.assertEqual(set(outcomes), {"renew", "revoke"})

            revoke_status, revoke_result = outcomes["revoke"]
            self.assertEqual(
                revoke_status, "ok", f"revocation failed: {revoke_result!r}"
            )
            self.assertEqual(revoke_result["leases"], [permanent])

            renew_status, renew_result = outcomes["renew"]
            if renew_status == "ok":
                self.assertEqual(
                    renew_result["leases"],
                    [dict(temporary, expiresAt=205), permanent],
                )
            else:
                self.assertIsInstance(renew_result, PermissionError)

            # No resurrection, checked through fresh connections, and no
            # stale renewal can bring the revoked seat back.
            self.assertEqual(self.open().snapshot()["leases"], [permanent])
            self.assertEqual(self.open().available(), ["seat:0"])
            with self.assertRaises(PermissionError):
                renewer.renew("seat:0", temporary["generation"], ttl_ms=100)
            with self.assertRaises(PermissionError):
                temporary_holder.fenced(
                    temporary, "use", lambda *_: self.fail("old receipt accepted")
                )
            generation, revision = permanent_holder.fenced(
                permanent, "use", lambda g, r: (g, r)
            )
            self.assertEqual(generation, permanent["generation"])
            self.assertGreater(revision, permanent["generation"])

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

    def test_automatic_publication_and_expiry_refresh(self):
        out = self.path.parent / "authority.json"
        dbpath = self.path.parent / "published-authority.db"
        host = AccountLeases(
            dbpath,
            resources=["seat"],
            roles={"occupant": ["use"]},
            authenticate=lambda: self.account,
            may_manage=lambda _: True,
            stopped=lambda: self.stopped,
            clock=lambda: self.now,
            publication_path=out,
            initialize=True,
        )
        grant = host.grant("alice", "seat", "occupant", ttl_ms=5)
        self.assertEqual(json.loads(out.read_bytes()), grant)
        self.now = 105
        with host.publisher(interval=0.01):
            deadline = time.monotonic() + 1
            while (
                time.monotonic() < deadline and json.loads(out.read_bytes())["leases"]
            ):
                time.sleep(0.01)
            self.assertEqual(json.loads(out.read_bytes())["leases"], [])
        self.assertFalse(out.exists())
        with self.assertRaises(PermissionError):
            host.grant("alice", "seat", "occupant")

    def test_never_replace_unrelated_database_or_symlink(self):
        unrelated = self.path.parent / "unrelated"
        unrelated.write_bytes(b"keep")
        link = self.path.parent / "link"
        link.symlink_to(unrelated)
        for path in (self.path, Path(str(self.path) + "-wal"), unrelated, link):
            with self.assertRaises(PermissionError):
                self.host.publish(path)
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertEqual(self.host.available(), ["seat:0", "seat:1"])

    def test_publisher_failure_withdraws_and_nonadmin_does_not_publish(self):
        out = self.path.parent / "authority.json"
        self.host.publication_path = out
        self.account = "holder"
        self.host.may_manage = lambda _: False
        with self.assertRaises(PermissionError), self.host.publisher(interval=0.01):
            self.fail("non-admin unexpectedly published")
        self.assertFalse(out.exists())

    def test_revoke_publishes_and_replacement_survives_close(self):
        out = self.path.parent / "leased.json"
        dbpath = self.path.parent / "leased.db"
        host = AccountLeases(
            dbpath,
            resources=["seat"],
            roles={"occupant": ["use"]},
            authenticate=lambda: self.account,
            may_manage=lambda _: True,
            stopped=lambda: self.stopped,
            clock=lambda: self.now,
            publication_path=out,
            initialize=True,
        )
        lease = host.grant("alice", "seat", "occupant")["leases"][0]
        snap = host.revoke("seat", lease["generation"])
        self.assertEqual(json.loads(out.read_bytes()), snap)
        replacement = out.with_suffix(".replacement")
        replacement.write_text("unrelated")
        replacement.replace(out)
        host.close()
        self.assertEqual(out.read_text(), "unrelated")

    def test_cross_process_style_competing_authority_refused(self):
        out = self.path.parent / "exclusive.json"
        kwargs = {
            "resources": ["seat"],
            "roles": {"occupant": ["use"]},
            "authenticate": lambda: self.account,
            "may_manage": lambda _: True,
            "stopped": lambda: self.stopped,
            "clock": lambda: self.now,
            "publication_path": out,
        }
        path = self.path.parent / "exclusive.db"
        first = AccountLeases(path, initialize=True, **kwargs)
        try:
            with self.assertRaises(PermissionError):
                AccountLeases(path, initialize=False, **kwargs)
        finally:
            first.close()

    def test_background_refresh_failure_withdraws_own_file(self):
        out = self.path.parent / "failure.json"
        dbpath = self.path.parent / "failure.db"
        host = AccountLeases(
            dbpath,
            resources=["seat"],
            roles={"occupant": ["use"]},
            authenticate=lambda: self.account,
            may_manage=lambda _: True,
            stopped=lambda: self.stopped,
            clock=lambda: self.now,
            publication_path=out,
            initialize=True,
        )
        original = host.publish
        calls = [0]

        def failing(path):
            calls[0] += 1
            if calls[0] > 1:
                raise OSError("refresh failure")
            return original(path)

        host.publish = failing
        with host.publisher(interval=0.01):
            deadline = time.monotonic() + 1
            while out.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(out.exists())
        host.close()


if __name__ == "__main__":
    unittest.main()
