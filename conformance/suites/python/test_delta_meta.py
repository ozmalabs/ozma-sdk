# SPDX-License-Identifier: MIT
import importlib.util
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk import inventory_store
from ozma_sdk.delta_index import Index
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_meta import SCHEMA, MetaChanges
from ozma_sdk.delta_native import publish_code, publish_snapshots


class MetaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = Ledger(self.root / 'history')
        self.authority = MetaChanges(
            self.ledger,
            'release',
            authorize=lambda actor, action, scope, key: scope != 'hidden',
            verify=lambda approval, leaf, point: (approval, leaf, point) in self.proofs,
        )
        self.proofs = set()
        self.doc = self.ledger.append('doc', 'amendment', 1)
        self.plan = self.ledger.append('infra', 'plan', 'terraform')

    def test_rollup(self):
        m = self.authority
        path = self.root / 'inventory'
        inventory_store.init(path, {'devices': [], 'locations': []})
        data = publish_snapshots(self.ledger, inventory_store, path, scope='inventory')[0]
        graph = json.loads(
            (Path(__file__).resolve().parents[2] / 'golden/code-graph-draft-1.json').read_bytes()
        )
        code = list(publish_code(self.ledger, graph, scope='code').values())[-1]
        pr = m.propose('Alice', 'PR-1', 'Code and document', [code, self.doc])
        mr = m.propose('Bob', 'MR-2', 'Inventory and document', [data, self.doc])
        reviewed = m.review('Reviewer', mr, True)
        package = m.propose('Carol', 'Release', 'Roll up', [pr, reviewed, self.plan])
        m.propose('Alice', 'PR-1', 'Amended', [self.plan], expected=pr)
        leaves = m.inspect('Dave', 'Release')['leaves']
        self.assertEqual(leaves, [code, self.doc, data, self.plan])
        approval = m.review('Dave', package, True)
        with self.assertRaises(ValueError):
            m.applied('Ops', approval, {})
        evidence = {p: self.ledger.append('ops', 'observed', p, parents=[approval]) for p in leaves}
        with self.assertRaises(ValueError):
            m.applied('Ops', approval, evidence)
        self.proofs.update((approval, k, v) for k, v in evidence.items())
        unrelated = self.ledger.append('ops', 'observed', 'unrelated')
        self.proofs.add((approval, code, unrelated))
        with self.assertRaises(ValueError):
            m.applied('Ops', approval, {**evidence, code: unrelated})
        point = m.applied('Ops', approval, evidence)
        index = Index(self.root / 'analytics', {'release'})
        index.refresh(self.ledger)
        self.assertNotIn('applied', index.counts(approval)['status'])
        self.assertEqual(index.counts(point)['status']['applied'], 1)
        self.assertIn(point, self.ledger.impact(code))
        reopened = MetaChanges(self.ledger, 'release', authorize=m.authorize)
        self.assertEqual(reopened.inspect('Dave', 'Release')['status'], 'applied')
        with self.assertRaises(ValueError):
            m.propose('Carol', 'Release', 'reuse', [code], expected=point)

    def test_review_replacement(self):
        m = self.authority
        old = m.propose('a', 'PR', 'Initial', [self.doc])
        with self.assertRaises(PermissionError):
            m.review('a', old, True)
        approved = m.review('b', old, True)
        current = m.propose('a', 'PR', 'Updated', [self.doc, self.plan], expected=approved)
        with self.assertRaises(ValueError):
            m.applied('c', approved, {})
        with self.assertRaises(ValueError):
            m.propose('a', 'PR', 'cycle', [old], expected=current)

        def decide(actor):
            try:
                return m.review(actor, current, False)
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(bool(p) for p in pool.map(decide, ['b', 'c'])), 1)
        self.assertEqual(m.inspect('a', 'PR')['status'], 'rejected')

    def test_bad_members(self):
        with self.assertRaises(KeyError):
            self.authority.inspect('a', 'absent')
        fake = self.ledger.append('release', SCHEMA, {'members': [self.doc]})
        for members in ([fake], [], [self.doc, self.doc], ['unknown']):
            with self.assertRaises(ValueError):
                self.authority.propose('author', 'id', 'bad', members)
        secret = self.ledger.append('hidden', 'internal', 1)
        with self.assertRaises(PermissionError):
            self.authority.propose('author', 'id', 'bad', [secret])
        child = self.authority.propose('author', 'child', 'child', [self.doc])
        limited = MetaChanges(self.ledger, 'release', authorize=lambda a, b, scope, k: scope != 'doc')
        with self.assertRaises(PermissionError):
            limited.propose('author', 'rollup', 'Denied', [child])

    @unittest.skipUnless(
        importlib.util.find_spec('jsonschema') and importlib.util.find_spec('cryptography'),
        'optional schema and signing checks',
    )
    def test_signed_meta_history(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from jsonschema import Draft202012Validator
        from ozma_sdk.ozma_delta import Replica, Subscription

        schema = Path(__file__).resolve().parents[3] / 'spec/schemas/core/meta-change-draft-1.schema.json'
        validator = Draft202012Validator(json.loads(schema.read_bytes()))
        pr = self.authority.propose('a', 'PR', 'Title', [self.doc])
        approval = self.authority.review('b', pr, True)
        proof = self.ledger.append('doc', 'observed', 1, parents=[approval])
        self.proofs.add((approval, self.doc, proof))
        end = self.authority.applied('ops', approval, {self.doc: proof})
        signer = Ed25519PrivateKey.generate()
        stream = Subscription(self.ledger, 'team', ['doc', 'release'], signer='host', private_key=signer)
        copy = Replica(self.root / 'copy', 'team', {'host': signer.public_key()})
        copy.ingest(stream.page(limit=50)['events'])
        self.assertEqual(copy.cursor(), end)
        refs = [row['ref'] for row in copy.ledger.feed() if row['kind'] == SCHEMA]
        self.assertEqual([ref['status'] for ref in refs], ['open', 'approved', 'applied'])
        for ref in refs:
            validator.validate(ref)
