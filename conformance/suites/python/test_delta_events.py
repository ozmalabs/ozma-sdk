# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_events import envelope, verify_event
from ozma_sdk.delta_ledger import _json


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


if __name__ == '__main__':
    unittest.main()
