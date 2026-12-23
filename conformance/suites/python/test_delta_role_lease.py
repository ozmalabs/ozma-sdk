# SPDX-License-Identifier: MIT
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from ozma_sdk.delta_role_lease import RoleLeases


def actor(name):
    return dict(
        agent=name,
        session="s." + name,
        controller="c." + name,
        lineage=["root." + name],
        expiresAt=200,
    )


class RoleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "authority.db"
        self.now = 100
        self.identity = actor("alice")
        self.policy = dict(
            scope="case",
            epoch=1,
            graph="graph1",
            control="control1",
            maxTtl=20,
            expiresAt=180,
            roles={"author": ["edit"], "reviewer": ["check"]},
            conflicts=[["reviewer", "author"]],
        )
        self.stop = False
        self.until = 170
        self.host = self.open()

    def open(self):
        return RoleLeases(
            self.path,
            scope="case",
            authenticate=lambda: self.identity,
            policy=lambda: self.policy,
            eligible=lambda *_: self.until,
            stopped=lambda: self.stop,
            clock=lambda: self.now,
        )

    def test_writer_and_checker_conflict_survives_restart_and_aliases(self):
        lease = self.host.acquire("author", 10, request_id="one")
        self.host.release(lease, request_id="two")
        for key in ("agent", "controller", "lineage"):
            self.identity = actor("bob")
            self.identity[key] = actor("alice")[key]
            with self.assertRaises(PermissionError):
                self.open().acquire("reviewer", 10, request_id=key)
        self.identity = actor("bob")
        self.open().acquire("reviewer", 10, request_id="three")
        with self.assertRaises(PermissionError):
            self.host.acquire("author", 10, request_id="four")

    def test_checker_then_writer_after_release(self):
        lease = self.host.acquire("reviewer", 10, request_id="one")
        self.host.release(lease, request_id="two")
        for key in ("agent", "controller", "lineage"):
            self.identity = actor("bob")
            self.identity[key] = actor("alice")[key]
            with self.assertRaises(PermissionError):
                self.open().acquire("author", 10, request_id=key)
        self.identity = actor("bob")
        self.open().acquire("author", 10, request_id="three")
        with self.assertRaises(PermissionError):
            self.host.acquire("reviewer", 10, request_id="four")

    def test_revision_replay_and_takeover(self):
        lease = self.host.acquire("author", 10, request_id="a")
        self.assertEqual(self.open().acquire("author", 10, request_id="a"), lease)
        self.assertEqual(len(self.host.ledger.feed()), 1)
        with self.assertRaises(PermissionError):
            self.host.acquire("author", 11, request_id="a")
        self.now += 1
        new = self.host.renew(lease, 12, request_id="b")
        with self.assertRaises(PermissionError):
            self.host.release(lease, request_id="c")
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "edit", self.fail)
        self.assertEqual(self.host.fenced(new, "edit", lambda *args: args), (1, 2))
        self.now = new["expiresAt"]
        with self.assertRaises(PermissionError):
            self.host.renew(new, 2, request_id="d")
        self.now -= 1
        with self.assertRaises(PermissionError):
            self.host.fenced(new, "edit", self.fail)
        self.now += 1
        second = self.open().acquire("author", 5, request_id="e")
        self.assertEqual(second["generation"], 2)
        with self.assertRaises(PermissionError):
            self.host.release(new, request_id="f")
        self.assertEqual(self.host.fenced(second, "edit", lambda *args: args), (2, 1))

    def test_two_profiles_and_expiry_cap(self):
        self.policy.update(
            roles={"proposer": ["submit"], "approver": ["accept"]},
            conflicts=[["proposer", "approver"]],
        )
        self.until = 103
        lease = self.host.acquire("approver", 19, request_id="a")
        self.assertEqual(lease["expiresAt"], 103)
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "submit", self.fail)
        self.stop = True
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "accept", self.fail)
        self.host.release(lease, request_id="b")
        self.stop = False
        with self.assertRaises(PermissionError):
            self.host.acquire("proposer", 2, request_id="c")

    def test_old_lease_must_survive_renewal_commit(self):
        lease = self.host.acquire("author", 5, request_id="start")
        self.now = 104

        def delayed(*_):
            self.now = 105
            return self.until

        self.host.eligible = delayed
        with self.assertRaises(PermissionError):
            self.host.renew(lease, 20, request_id="late")
        self.assertEqual(len(self.host.ledger.feed()), 1)
        self.now = 104
        with self.assertRaises(PermissionError):
            self.open().fenced(
                lease, "edit", lambda *_: self.fail("clock rollback admitted")
            )

    def test_refused_admission_preserves_new_policy_floor(self):
        lease = self.host.acquire("author", 10, request_id="start")

        def rotate(*_):
            self.policy["epoch"] = 2
            return self.until

        self.host.eligible = rotate
        with self.assertRaises(PermissionError):
            self.host.renew(lease, 15, request_id="rotate")
        self.policy["epoch"] = 1
        with self.assertRaises(PermissionError):
            self.open().fenced(
                lease, "edit", lambda *_: self.fail("policy rollback admitted")
            )

    def test_expiry_during_final_eligibility(self):
        calls = []

        def delayed(*_):
            calls.append(1)
            if len(calls) == 2:
                self.now += 5
            return self.until

        self.host.eligible = delayed
        with self.assertRaises(PermissionError):
            self.host.acquire("author", 5, request_id="late")
        self.assertFalse(self.host.ledger.feed())

    def test_stop_during_last_identity_read_blocks_use_and_renewal(self):
        lease = self.host.acquire("author", 10, request_id="start")
        for operation, last in [("use", 2), ("renew", 3)]:
            calls = []
            self.stop = False

            def authenticate():
                calls.append(1)
                if len(calls) == last:
                    self.stop = True
                return self.identity

            self.host.authenticate = authenticate
            with self.assertRaises(PermissionError):
                if operation == "use":
                    self.host.fenced(
                        lease, "edit", lambda *_: self.fail("entered while stopped")
                    )
                else:
                    self.host.renew(lease, 15, request_id="renew")
            self.assertEqual(len(calls), last)
        self.assertEqual(len(self.host.ledger.feed()), 1)

    def test_no_policy_rollback(self):
        lease = self.host.acquire("author", 10, request_id="a")
        self.policy["epoch"] = 2
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "edit", self.fail)
        self.policy["epoch"] = 1
        with self.assertRaises(PermissionError):
            self.host.fenced(lease, "edit", self.fail)

    def test_expired_session_preserves_clock_floor(self):
        lease = self.host.acquire("author", 10, request_id="start")
        self.now = self.identity["expiresAt"]
        with self.assertRaises(PermissionError):
            self.host.fenced(
                lease, "edit", lambda *_: self.fail("expired session admitted")
            )
        self.now = 101
        with self.assertRaises(PermissionError):
            self.open().fenced(
                lease, "edit", lambda *_: self.fail("expired session revived")
            )

    def test_explicit_revocation_during_pause(self):
        lease = self.host.acquire("author", 10, request_id="a")
        self.identity = actor("governor")
        self.stop = True
        with self.assertRaises(PermissionError):
            self.host.revoke(lease, request_id="b")
        self.host.may_revoke = lambda agent, role, epoch: (
            agent == "governor" and role == "author" and epoch == 1
        )
        self.host.revoke(lease, request_id="c")
        self.identity = actor("alice")
        self.stop = False
        with self.assertRaises(PermissionError):
            self.host.renew(lease, 10, request_id="d")
        with self.assertRaises(PermissionError):
            self.open().acquire("reviewer", 10, request_id="e")

    def test_concurrent_conflicting_acquisition(self):
        def attempt(role):
            try:
                return self.open().acquire(role, 10, request_id=role)
            except PermissionError:
                return None

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(
                sum(bool(x) for x in pool.map(attempt, ["author", "reviewer"])), 1
            )

    def test_missing_provenance_and_boolean_time(self):
        self.identity["lineage"] = []
        with self.assertRaises(PermissionError):
            self.host.acquire("author", 10, request_id="a")
        self.identity = actor("alice")
        with self.assertRaises(PermissionError):
            self.host.acquire("author", True, request_id="b")
