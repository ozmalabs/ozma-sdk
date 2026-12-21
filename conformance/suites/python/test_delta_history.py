# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ozma_sdk.delta_history import counts, project_run
from ozma_sdk.delta_structure import create
from ozma_sdk.ozma_delta import Conflict, Ledger, Replica, Structured, Subscription


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = create('brief', ['sensitive'], [])
        self.doc = Structured(
            self.root / 'doc', self.base, authorize=lambda *_: True, validate=lambda _: True
        )
        self.ledger = Ledger(self.root / 'events')

    def test_retirement(self):
        block = self.base['blocks'][0]
        change = self.doc.propose_blocks('author', 0, [{'op': 'delete', 'id': block['id']}])
        self.doc.review('owner', change, True)
        with self.assertRaises(Conflict):
            self.doc.propose_blocks('author', 1, [{'op': 'insert', 'block': block, 'before': None}])

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional signing')
    def test_signed_history(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        block = create('brief', [], [[['private']]])['blocks'][0]
        change = self.doc.propose_blocks('author', 0, [{'op': 'insert', 'block': block, 'before': None}])
        first = self.doc.project('host', self.ledger)
        self.doc.review('owner', change, True)
        last = self.doc.project('host', self.ledger)
        self.assertEqual(last, self.doc.project('host', self.ledger))
        worker = SimpleNamespace(
            scope='workflow:one',
            digest='fixture',
            status=lambda: {'audit': [{'node': 'deploy', 'status': 'succeeded'}]},
        )
        end = project_run(worker, self.ledger, parents=[last])
        key = Ed25519PrivateKey.generate()
        stream = Subscription(self.ledger, 'report', ['brief', worker.scope], signer='host', private_key=key)
        replica = Replica(self.root / 'replica', 'report', {'host': key.public_key()})
        replica.ingest(stream.page(limit=50)['events'])
        self.assertNotIn('private', str(replica.ledger.feed()))
        self.assertEqual(sum(counts(replica.ledger, first).values()), 1)
        self.assertEqual(sum(counts(replica.ledger, end).values()), 3)
        self.assertEqual(replica.ledger.impact(first), [last, end])
        with self.assertRaises(ValueError):
            counts(replica.ledger, 'missing')
