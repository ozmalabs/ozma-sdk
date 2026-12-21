# SPDX-License-Identifier: MIT
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from ozma_sdk.delta_review import _hash
from ozma_sdk.ozma_delta import Changes, IncidentReviews, Ledger


class Reviews(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "ledger"
        self.enabled = True
        self.rule = {
            "id": "test",
            "version": 1,
            "dimension": "claims",
            "path": "sample.py",
            "incident": "fixture",
            "question": "Is it guarded?",
            "condition": "guard present",
            "bad": "a" * 40,
            "good": "b" * 40,
        }
        self.packet = {
            "schema": "ozma.incident-review/1",
            "project": "lab",
            "base": "a" * 40,
            "head": "b" * 40,
            "criterion": self.rule,
            "fingerprint": _hash(["lab", "test", "sample.py"]),
            "approval": None,
            "before": {"outcome": "fail", "score": 2, "line": 1, "blob": "1" * 64},
            "after": {"outcome": "pass", "score": 2, "line": 2, "blob": "2" * 64},
        }
        self.changes = self.open()
        self.changes.create(
            "host", "policy", "policy", {"reviewers": ["reader"], "quorum": 1}
        )

    def open(self):
        return Changes(
            Ledger(self.path),
            "lab",
            authorize=lambda a, op, s, k: (
                self.enabled
                and s == "lab"
                and a in ("host", "reader", "other")
                and op in ("read", "create")
            ),
            admit=lambda a, k, kind, old, value: (
                old is None and kind in ("policy", "incident-review")
            ),
        )

    def record(self, packet, actor="reader", changes=None, replay=None):
        store = IncidentReviews(
            changes or self.changes,
            "policy",
            "lab",
            replay=replay or (lambda *_: self.packet),
        )
        return store.record(
            actor, "host", packet, base="a" * 40, head="b" * 40, criterion=self.rule
        )

    def test_race_restart_and_revoke(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(self.record, [self.packet, self.packet])
        self.assertEqual(first, second)
        reopened = self.open()
        self.assertEqual(first, self.record(self.packet, changes=reopened))
        self.assertEqual(len(reopened.history("reader", first["id"])), 1)
        self.enabled = False
        with self.assertRaises(PermissionError):
            self.record(self.packet)

    def test_independence(self):
        for actor in ("host", "other"):
            with self.assertRaises(PermissionError):
                self.record(self.packet, actor)

    def test_revoked_during_replay(self):
        def revoke(*_):
            self.enabled = False
            return self.packet

        with self.assertRaises(PermissionError):
            self.record(self.packet, replay=revoke)

    def test_changed_subject(self):
        for changes in [
            {"project": "other"},
            {"head": "c" * 40},
            {"approval": True},
            {"criterion": dict(self.rule, version=2)},
            {"fingerprint": "0" * 64},
        ]:
            packet = dict(self.packet, **changes)
            with self.assertRaises(ValueError):
                self.record(packet, replay=lambda *_, result=packet: result)

    def test_inconsistent_evidence(self):
        for change in [
            {"score": 1},
            {"line": True},
            {"blob": None},
            {"outcome": "hold"},
        ]:
            packet = deepcopy(self.packet)
            packet["after"].update(change)
            with self.assertRaises(ValueError):
                self.record(packet, replay=lambda *_, result=packet: result)

    def test_altered_retry(self):
        self.record(self.packet)
        changed = deepcopy(self.packet)
        changed["after"]["line"] += 1
        with self.assertRaises(ValueError):
            self.record(changed)
        with self.assertRaises(ValueError):
            self.record(changed, replay=lambda *_: changed)
