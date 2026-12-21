# SPDX-License-Identifier: MIT
import json
import tempfile
import unittest
from pathlib import Path

from ozma_sdk import change_ir
from ozma_sdk.coauthor import Conflict, Document
from ozma_sdk.delta_anchors import Anchor, Resource
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_offline import checkout, replace


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'db'
        self.doc = Document(self.path, '🌱 one two', resource=Resource('org', 'document', 'brief'))
        self.user = self.doc.join('Alice', review=True)
        self.state = self.doc.state(self.user)
        self.branch = checkout(self.state)
        replace(self.branch, 2, 5, 'first')
        replace(self.branch, 6, 9, 'second')

    def test_restart_replay_and_export(self):
        anchor = Anchor.capture(self.doc.resource, self.state, 6, 9)
        self.doc.edit(self.user, 0, 0, 0, 'Hi ', False)
        new = Document(self.path)
        user = new.join('Alice', review=True)
        state = new.submit(user, json.loads(json.dumps(self.branch)))
        self.assertEqual(anchor.resolve(state), (9, 12))
        self.assertEqual(new.submit(user, self.branch), state)
        state = new.review_many(user, 1, [2, 3], 'accepted')
        self.assertEqual(state['text'], 'Hi 🌱 first second')
        self.assertEqual(new.submit(user, self.branch), state)
        with self.assertRaises(ValueError):
            anchor.resolve(state)
        ledger = Ledger(self.root / 'ledger')
        source = ledger.append('inventory', 'request', 'brief')
        tip = new.project(ledger, parents=[source])
        self.assertEqual(new.project(ledger, parents=[source]), tip)
        self.assertEqual(len(ledger.impact(source)), 3)
        self.assertNotIn('second', json.dumps(ledger.feed()))
        self.assertNotIn(user, json.dumps(ledger.feed()))
        with self.assertRaises(Conflict):
            new.submit(new.join('Bob'), self.branch)

    def test_batch_rolls_back(self):
        prior = self.doc.edit(self.user, 0, 6, 9, 'changed', False)
        with self.assertRaises(Conflict):
            self.doc.submit(self.user, self.branch)
        self.assertEqual(self.doc.state(self.user), prior)

    def test_document_to_code_and_inventory(self):
        self.doc.submit(self.user, self.branch)
        self.doc.review_many(self.user, 0, [1, 2], 'accepted')
        ledger = Ledger(self.root / 'effects')
        decision = self.doc.project(ledger)
        fixture = Path(__file__).resolve().parents[2] / 'golden/code-graph-draft-1.json'
        code = change_ir.from_code(json.loads(fixture.read_bytes()), scope='code:project')
        mapped = ledger.ingest(code, parents=[decision])
        inventory = change_ir.from_inventory([(0, {'devices': [], 'locations': []})], scope='data:inventory')
        last = ledger.ingest(inventory, parents=list(mapped.values()))['0']
        self.assertIn(last, ledger.impact(decision))

    def test_wrong_document_and_role(self):
        other = Document(self.root / 'other', self.state['text'])
        with self.assertRaises(Conflict):
            other.submit(other.join('Alice'), self.branch)
        with self.assertRaises(PermissionError):
            self.doc.submit(self.doc.join('Reader', edit=False), self.branch)
        with self.assertRaises(ValueError):
            Document(self.path, resource=other.resource)
        with self.assertRaises(Conflict):
            self.doc.submit(self.user, {**self.branch, 'base': 'bad'})
