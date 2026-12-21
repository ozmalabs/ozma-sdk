# SPDX-License-Identifier: MIT
import importlib.util
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk.ozma_delta import Changes, Ledger


class ChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / 'changes')
        self.denied = set()
        self.admissible = True
        self.c = Changes(
            self.ledger,
            'team',
            authorize=lambda a, op, s, k: (a, op, k) not in self.denied,
            admit=lambda *_: self.admissible,
        )
        self.rule = self.c.create(
            'host', 'rules', 'policy', {'reviewers': ['r1', 'r2', 'alice', 'bob', 'new'], 'quorum': 2}
        )
        self.base = self.c.create(
            'host', 'goal', 'request', {'outcome': '1000', 'contract': 'measure'}, policy='rules'
        )

    def propose(self, key='a'):
        return self.c.propose(
            'alice', key, 'goal', self.base, 'Raise', {'outcome': '2000', 'contract': 'measure'}
        )

    def approve(self, key, p):
        vote = self.c.review('r1', key, p, True)
        return self.c.review('r2', key, vote, True)

    def test_amend_amendment(self):
        c = self.c
        a = self.propose()
        vote = c.review('r1', 'a', a, True)

        def intent(n):
            return {'title': 'Raise', 'desired': {'outcome': n, 'contract': 'measure'}}

        b = c.propose('bob', 'b', 'a', vote, 'Reduce', intent('1500'))
        third = c.propose('new', 'c', 'b', b, 'Compromise', {'title': 'Reduce', 'desired': intent('1750')})
        self.approve('c', third)
        self.assertEqual(c.read('r1', 'goal')['point'], self.base)
        self.assertEqual(c.read('r1', 'a')['point'], vote)
        with self.assertRaises(ValueError):
            c.review('r1', 'b', b, True)
        self.approve('b', c.read('r1', 'b')['point'])
        revised = c.read('r1', 'a')
        self.assertEqual(revised['votes'], [])
        self.assertEqual(c.diff('r1', 'a')[0]['after'], ['1750'])
        for person in ['alice', 'bob', 'new']:
            with self.assertRaises(PermissionError):
                c.review(person, 'a', revised['point'], True)
        self.approve('a', revised['point'])
        self.assertEqual(c.read('r1', 'goal')['value']['outcome'], '1750')
        self.assertEqual(c.read('r1', 'a', point=a)['value'], intent('2000'))
        self.assertIn(c.read('r1', 'goal')['point'], self.ledger.impact(third))
        self.assertEqual(
            [r['status'] for r in c.history('r1', 'a')], ['open', 'open', 'open', 'open', 'accepted']
        )
        self.assertEqual(c.history('r1', 'a')[1]['votes'], ['r1'])

    def test_policy_transition(self):
        old = self.propose()
        policy = self.c.propose(
            'alice', 'relax', 'rules', self.rule, 'New reviewers', {'reviewers': ['outsider'], 'quorum': 1}
        )
        with self.assertRaises(PermissionError):
            self.c.review('outsider', 'relax', policy, True)
        self.approve('relax', policy)
        with self.assertRaisesRegex(ValueError, 'stale policy'):
            self.c.review('r1', 'a', old, True)
        self.c.review('outsider', 'fresh', self.propose('fresh'), True)
        self.assertEqual(self.c.read('host', 'goal')['version'], 2)

    def test_stale_ancestry_and_nested_shape(self):
        proposal = self.propose()
        desired = {'title': 'Amended', 'desired': {'outcome': '1750', 'contract': 'measure'}}
        amend = self.c.propose('bob', 'b', 'a', proposal, 'Adjust', desired)
        self.c.review('r1', 'a', proposal, True)
        with self.assertRaisesRegex(ValueError, 'stale proposal ancestry'):
            self.c.review('r1', 'b', amend, True)
        latest = self.c.read('bob', 'a')['point']
        with self.assertRaises(ValueError):
            self.c.propose('bob', 'c', 'a', latest, 'bad', {**desired, 'votes': ['r1']})
        self.denied.add(('bob', 'read', 'goal'))
        with self.assertRaises(PermissionError):
            self.c.read('bob', 'b')

    def test_amendment_cannot_exhaust_quorum(self):
        rule = {'reviewers': ['alice', 'bob', 'r1'], 'quorum': 2}
        self.c.create('host', 'tight', 'policy', rule)
        base = self.c.create('host', 'x', 'data', {'v': 0}, policy='tight')
        first = self.c.propose('alice', 'p', 'x', base, 'one', {'v': 1})
        amend = self.c.propose('bob', 'q', 'p', first, 'two', {'title': 'two', 'desired': {'v': 2}})
        vote = self.c.review('r1', 'q', amend, True)
        with self.assertRaisesRegex(ValueError, 'insufficient independent'):
            self.c.review('alice', 'q', vote, True)
        self.assertEqual(self.c.read('alice', 'p')['point'], first)
        self.assertEqual(self.c.read('alice', 'q')['point'], vote)

    def test_races_and_rollback(self):
        point = self.propose()

        def vote(person):
            try:
                return self.c.review(person, 'a', point, True)
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(vote, ['r1', 'r2'])), 1)
        previous = self.c.read('host', 'a')
        self.denied.add((previous['votes'][0], 'review', 'goal'))
        with self.assertRaises(PermissionError):
            self.c.review('bob', 'a', previous['point'], True)
        self.denied.clear()
        before = self.ledger.feed()
        self.admissible = False
        with self.assertRaises(ValueError):
            self.c.review('bob', 'a', previous['point'], True)
        self.assertEqual(self.ledger.feed(), before)

    @unittest.skipUnless(importlib.util.find_spec('jsonschema'), 'optional schema validator')
    def test_schema(self):
        from jsonschema import Draft202012Validator

        path = Path(__file__).resolve().parents[3] / 'spec/schemas/core/change-resource-draft-1.schema.json'
        validator = Draft202012Validator(json.loads(path.read_bytes()))
        self.approve('a', self.propose())
        for row in self.ledger.feed():
            validator.validate(row['ref'])
