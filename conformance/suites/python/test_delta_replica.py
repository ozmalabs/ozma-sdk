# SPDX-License-Identifier: MIT
import os
import tempfile
import unittest

from ozma_sdk.delta_events import envelope
from ozma_sdk.delta_ledger import _json
from ozma_sdk.delta_replica import Replica


class DeltaReplicaTests(unittest.TestCase):
    def setUp(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PrivateKey,
            )
        except ImportError:
            self.skipTest('cryptography is optional')
        self.private = Ed25519PrivateKey.generate()
        self.keys = {'signer': self.private.public_key()}
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'replica.sqlite')

    def tearDown(self):
        self.tmp.cleanup()

    def event(self, ref, parents=()):
        import hashlib

        parents = list(parents)
        point = hashlib.sha256(_json(['s', 'k', ref, parents]).encode()).hexdigest()
        record = {'point': point, 'scope': 's', 'kind': 'k', 'ref': ref, 'parents': parents}
        return envelope(record, signer='signer', private_key=self.private), point

    def test_atomic_page_replay_and_restart(self):
        first, p1 = self.event({'n': 1})
        second, p2 = self.event({'n': 2}, [p1])
        replica = Replica(self.path, 'stream', self.keys)
        self.assertEqual(replica.ingest([first, second], after=None), p2)
        with self.assertRaises(ValueError):
            replica.ingest([first], after=p2)
        self.assertEqual(replica.cursor(), p2)
        self.assertEqual(replica.ingest([first, second], after=None), p2)
        self.assertEqual(Replica(self.path, 'stream', self.keys).cursor(), p2)

        missing, _ = self.event({'n': 3}, ['f' * 64])
        with self.assertRaises(ValueError):
            replica.ingest([self.event({'n': 4})[0], missing], after=p2)
        self.assertEqual(replica.cursor(), p2)
        with self.assertRaises(ValueError):
            replica.ingest([self.event({'n': 5})[0]], after=None)

    def test_untrusted_signer_rejected(self):
        event, _ = self.event({'n': 1})
        with self.assertRaises(ValueError):
            Replica(self.path, 'stream', {}).ingest([event])
        self.assertIsNone(Replica(self.path, 'stream', self.keys).cursor())

    def test_hidden_prerequisite_in_other_stream(self):
        first, point = self.event('private')
        Replica(self.path, 'private', self.keys).ingest([first])
        public = Replica(self.path, 'public', self.keys)
        child, _ = self.event('public', [point])
        with self.assertRaises(ValueError):
            public.ingest([child])
        self.assertIsNone(public.cursor())


if __name__ == '__main__':
    unittest.main()
