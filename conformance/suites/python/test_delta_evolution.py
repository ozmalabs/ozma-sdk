# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_federation import disclose, receive
from ozma_sdk.delta_intent import corrective, link, plan_requests, replan, trace
from ozma_sdk.ozma_delta import Changes, Ledger, Projects, Timeline


class Evolution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / 'db')
        self.hidden = set()
        self.c = self.authority('lab')

    def authority(self, scope):
        changes = Changes(
            self.ledger,
            scope,
            authorize=lambda a, op, s, k: (op, k) not in self.hidden,
            admit=lambda *_: True,
        )
        changes.create('host', 'rules', 'policy', {'reviewers': ['owner'], 'quorum': 1})
        return changes

    def create(self, key, kind, value):
        return self.c.create('host', key, kind, value, policy='rules')

    def test_history_and_replanning(self):
        c = self.c
        for name in ('production', 'inspection', 'check'):
            self.create(name, 'request', {'outcome': name, 'contract': 'meter'})
        for kind in ('evidence', 'decision', 'objective', 'requirement', 'commitment', 'benefit'):
            self.create(kind, kind, {'title': kind})
        for name, kind, left, right in [
            ('e', 'supports', 'evidence', 'decision'),
            ('r', 'verifies', 'decision', 'production'),
            ('i', 'requires', 'inspection', 'production'),
            ('o', 'realizes', 'production', 'objective'),
            ('b', 'measures', 'benefit', 'objective'),
            ('q', 'requires', 'objective', 'requirement'),
            ('p', 'commits', 'commitment', 'requirement'),
            ('meta', 'challenges', 'commitment', 'e'),
        ]:
            link(c, 'host', name, kind, left, right, 'rules')
        self.assertIn('objective', trace(c, 'host', 'evidence')['resources'])
        self.assertIn('benefit', trace(c, 'host', 'objective', reverse=True)['resources'])
        self.hidden.add(('read', 'decision'))
        with self.assertRaises(PermissionError):
            c.read('host', 'meta')
        self.hidden.clear()
        assignments = {
            k: {'duration': 1, 'assignee': 'a', 'capability': 'build'} for k in ('production', 'inspection')
        }
        p = Projects(c, verify=lambda *_: True)
        base = self.create(
            'project', 'project', p.baseline('host', plan_requests(c, 'host', 'Test', assignments, ['i']))
        )
        t = Timeline(c, clock=lambda: 100)
        state = t.record('host', 'evidence', 'established', valid_from=0, reason='calibrated')
        t.record('host', 'evidence', 'invalidated', valid_from=20, reason='recall', parents=[state])
        self.assertEqual(t.as_of('host', 'evidence', valid_at=30, known_at=100)['status'], 'established')
        amend, report = corrective(
            p,
            t,
            'host',
            'project',
            'evidence',
            valid_at=30,
            known_at=101,
            proposal='fix',
            review_node='check',
        )
        self.assertEqual(report['reconsider'], ['check', 'production', 'inspection'])
        c.review('owner', 'fix', amend, True)
        current = c.read('host', 'project')['point']
        plan = replan(p, 'host', 'project', base, current, running=['production'])
        self.assertEqual(plan['pause'], ['production'])
        self.assertEqual(plan['dispatch'], ['check'])
        from ozma_sdk.delta_intent import reconcile_plan

        calls = {}
        for _ in range(2):
            reconcile_plan(
                p, 'host', 'project', base, current, running=['production'], handler=calls.setdefault
            )
        self.assertEqual([v['action'] for v in calls.values()], ['pause', 'dispatch'])
        revision = c.read('host', 'evidence')['point']
        edit = c.propose('host', 'update', 'evidence', revision, 'new', {'title': 'next'})
        c.review('owner', 'update', edit, True)
        self.assertIsNone(t.as_of('host', 'evidence', valid_at=30, known_at=101))
        self.assertEqual(
            t.as_of('host', 'evidence', valid_at=30, known_at=101, revision=revision)['status'], 'invalidated'
        )
        self.assertNotIn('decision', trace(c, 'host', 'evidence')['resources'])
        self.assertIn('decision', trace(c, 'host', 'evidence', at=base)['resources'])

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional cryptography')
    def test_delegation(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        private = Ed25519PrivateKey.generate()
        peer = self.authority('buyer')
        revision = self.create('certificate', 'evidence', {'passed': True, 'internal': 'private'})
        rule = {
            'issuer': 'lab',
            'audience': 'buyer',
            'signer': 'device',
            'subject': 'certificate',
            'fields': ['passed'],
            'starts': 0,
            'expires': 5,
            'active': True,
        }
        pin = peer.create('host', 'trust', 'delegation', rule, policy='rules')
        event = disclose(self.c, 'host', peer, 'trust', private, now=1)
        self.assertNotIn('private', str(event))

        def accept(now):
            return receive(
                peer,
                'host',
                'trust',
                event,
                keys={'device': private.public_key()},
                now=now,
                expected=revision,
            )

        self.assertEqual(accept(2)[1], {'passed': True})
        with self.assertRaises(PermissionError):
            accept(5)
        proposal = peer.propose('host', 'revoke', 'trust', pin, 'revoke', {**rule, 'active': False})
        peer.review('owner', 'revoke', proposal, True)
        with self.assertRaises(PermissionError):
            accept(3)
