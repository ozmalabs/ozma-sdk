# SPDX-License-Identifier: MIT
import importlib.util
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from ozma_sdk.delta_devices import Devices


@unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional Ed25519 support')
class DeviceTests(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.devices = Devices(Path(self.tmp.name) / 'devices.sqlite')
        self.addCleanup(self.devices.db.close)
        self.key = Ed25519PrivateKey.generate()
        self.devices.enroll('alice', 'laptop', self.key.public_key())

    def test_authentication_is_action_bound_and_one_use(self):
        challenge = self.devices.challenge('laptop', 'read')
        self.assertIsNone(self.devices.authenticate('laptop', 'write', self.key.sign(challenge)))
        signature = self.key.sign(challenge)
        self.assertEqual(self.devices.authenticate('laptop', 'read', signature), 'alice')
        self.assertIsNone(self.devices.authenticate('laptop', 'read', signature))

    def test_revocation_and_reenrollment_are_rejected(self):
        self.devices.revoke('laptop')
        with self.assertRaises(ValueError):
            self.devices.challenge('laptop', 'read')
        with self.assertRaises(sqlite3.IntegrityError):
            self.devices.enroll('alice', 'laptop', self.key.public_key())

    def test_concurrent_consumption(self):
        signature = self.key.sign(self.devices.challenge('laptop', 'review'))

        def consume(_):
            other = Devices(Path(self.tmp.name) / 'devices.sqlite')
            with closing(other.db):
                return other.authenticate('laptop', 'review', signature)

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(consume, range(2)), ['alice', None])

    def test_grant_replaces_actions(self):
        self.devices.grant('alice', 'doc', {'read', 'write'})
        self.assertTrue(self.devices.authorize('doc', 'alice', 'write'))
        self.devices.grant('alice', 'doc', {'read'})
        self.assertFalse(self.devices.authorize('doc', 'alice', 'write'))
        self.assertTrue(self.devices.authorize('doc', 'alice', 'read'))


if __name__ == '__main__':
    unittest.main()
