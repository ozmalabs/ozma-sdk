# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_events import (
    envelope,
    failure_notification,
    record_failure,
    verify_event,
)
from ozma_sdk.delta_ledger import Ledger, _json


class FailureTests(unittest.TestCase):
    def test_reject_invalid_before_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / 'db')
            for code in (0, True, -1, 256):
                with self.assertRaises(ValueError):
                    record_failure(ledger, 'lab', project='sdk', head='a' * 40, signal='check', exit_code=code)
            self.assertEqual(ledger.feed(), [])


class DeltaEventTests(unittest.TestCase):
    def setUp(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PrivateKey,
            )
        except ImportError:
            self.skipTest('cryptography is optional')
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key()
        ref, parents = {'v': 1}, []
        import hashlib

        point = hashlib.sha256(_json(['scope', 'kind', ref, parents]).encode()).hexdigest()
        self.record = {'point': point, 'scope': 'scope', 'kind': 'kind', 'ref': ref, 'parents': parents}

    def test_round_trip_and_tamper_rejection(self):
        event = envelope(self.record, signer='key-1', private_key=self.private)
        self.assertEqual(verify_event(event, keys={'key-1': self.public}), self.record)
        for key in ({}, {'key-1': self.private}):
            with self.assertRaises((ValueError, TypeError)):
                verify_event(event, keys=key)
        changed = dict(event, extra=True)
        with self.assertRaises(ValueError):
            verify_event(changed, keys={'key-1': self.public})
        changed = dict(event, record=dict(self.record, scope='tampered'))
        with self.assertRaises(ValueError):
            verify_event(changed, keys={'key-1': self.public})
        changed = dict(event, signature='not base64!')
        with self.assertRaises(ValueError):
            verify_event(changed, keys={'key-1': self.public})

    def test_scoped_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'db'
            ledger = Ledger(path)
            parent = ledger.append('lab', 'run', {'number': 1})
            point = record_failure(ledger, 'lab', project='sdk', head='a' * 40, signal='check',
                                   exit_code=1, parents=[parent])
            row, = Ledger(path).feed(after=parent)
            event = envelope(row, signer='local', private_key=self.private)
            policy = {'scope': 'lab', 'project': 'sdk', 'signer': 'local', 'public_key': self.public}
            self.assertEqual(failure_notification(event, **policy), {'id': point, **row['ref']})
            for key in ('project', 'scope', 'signer'):
                with self.assertRaises((PermissionError, ValueError)):
                    failure_notification(event, **{**policy, key: 'different'})
            with self.assertRaises(PermissionError):
                failure_notification(envelope(ledger.feed()[0], signer='local', private_key=self.private), **policy)
            row['ref']['repair'] = True
            with self.assertRaises(ValueError):
                failure_notification({**event, 'record': row}, **policy)


if __name__ == '__main__':
    unittest.main()
