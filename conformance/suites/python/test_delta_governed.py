# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk import delta_adoption as native
from ozma_sdk import inventory_store, ozmads_code_graph
from ozma_sdk.delta_maintenance import monitor
from ozma_sdk.delta_observer import Observer
from ozma_sdk.delta_portfolio import portfolio
from ozma_sdk.delta_relations import anchor
from ozma_sdk.delta_structure import create, targets
from ozma_sdk.delta_structured import Structured
from ozma_sdk.ozma_delta import Changes, Governed, Ledger, Work, WorkQueue


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = Ledger(self.root / 'ledger')
        self.trusted = True
        self.c = Changes(self.ledger, 'org', authorize=lambda *_: True, admit=lambda *_: True)
        self.c.create('host', 'rules', 'policy', {'reviewers': ['owner'], 'quorum': 1})
        self.team = self.create(
            'staff',
            'team',
            {
                'version': 1,
                'members': {
                    'dev': {'active': True, 'capabilities': ['build']},
                    'owner': {'active': True, 'capabilities': ['verify']},
                },
                'pools': {},
            },
        )
        gate = self.create(
            'gate',
            'contract',
            {'checks': [{'field': 'status', 'op': 'eq', 'expected': 'matched'}], 'proof': 'test'},
        )
        self.create('build', 'request', {'outcome': 'match', 'contract': 'gate', 'contract_point': gate})
        self.p = Governed(
            self.c,
            'staff',
            verify=lambda *_: self.trusted,
            proofs={'test': lambda c, f: f.get('scope') == 'target'},
        )
        self.plan = {
            'title': 'Test',
            'nodes': {'build': {'assignee': 'dev', 'capability': 'build', 'parents': [], 'duration': 2}},
        }
        self.base = self.create('release', 'project', self.p.baseline('host', self.plan))
        self.work = Work(self.p, WorkQueue(self.root / 'queue'))
        self.attempt = self.work.enqueue('dev', 'release', self.base, 'build', self.base)

    def create(self, key, kind, value):
        return self.c.create('host', key, kind, value, policy='rules')

    def edit(self, key, value):
        point = self.c.read('host', key)['point']
        proposal = self.c.propose('host', 'edit-' + key, key, point, 'edit', value)
        self.c.review('owner', 'edit-' + key, proposal, True)
        return self.c.read('host', key)['point']

    def finish(self):
        self.assertEqual(self.work.run('dev', {'build': lambda *_: 'done'}, 10**10), self.attempt)
        self.assertEqual(self.work.queue.get(self.attempt)['result'], 'done')
        bad = self.ledger.append('org', 'sample', {'status': 'matched'}, parents=[self.attempt])
        with self.assertRaises(ValueError):
            self.p.satisfy('owner', 'release', self.base, 'build', self.attempt, bad)
        evidence = native.observe(
            self.ledger,
            'org',
            self.attempt,
            native.infrastructure,
            Observer(self.root / 'observer', 'target'),
            lambda: {'v': 1},
            {'v': 1},
        )
        return self.p.satisfy('owner', 'release', self.base, 'build', self.attempt, evidence)

    def test_transfer_history_and_maintenance(self):
        result = self.finish()

        def report(at):
            return portfolio(
                self.p,
                'owner',
                {'release': self.base},
                'staff',
                self.team,
                at=at,
                rates={'dev': 3, 'owner': 1},
                budget=5,
            )

        self.assertTrue(report(self.base)['remaining']['over_budget'])
        self.assertEqual(report(result)['remaining']['cost'], 0)
        self.assertIsNone(
            monitor(
                self.p,
                'host',
                'release',
                self.base,
                'build',
                lambda: {'status': 'matched', 'scope': 'target'},
                incident='health',
            )[1]
        )
        event, repair = monitor(
            self.p, 'host', 'release', self.base, 'build', lambda: {'status': 'drifted'}, incident='repair'
        )
        self.assertIn(repair, self.ledger.impact(event))
        self.plan['title'] = 'Revised'
        revised = self.edit('release', self.p.baseline('host', self.plan))
        self.trusted = False
        with self.assertRaises(ValueError):
            self.p.transfer('owner', 'release', self.base, revised, 'build')
        self.trusted = True
        self.assertIn(
            self.p.transfer('owner', 'release', self.base, revised, 'build'), self.ledger.impact(result)
        )

    def test_live_revocation(self):
        with self.assertRaises(KeyError):
            self.work.run('dev', {}, 10**10)
        self.assertEqual(self.work.queue.get(self.attempt)['status'], 'held')
        self.work.queue.release(self.attempt)
        team = self.c.read('host', 'staff')['value']
        team['members']['dev']['active'] = False
        self.edit('staff', team)
        with self.assertRaises(PermissionError):
            self.work.run('dev', {'build': lambda *_: self.fail()}, 10**10)

    def test_selected_plan(self):
        rules = {'optional': [], 'alternatives': [], 'when': {'build': 'needed'}, 'excludes': []}
        result = self.p.plan(
            'host',
            self.plan,
            rules,
            facts={'needed': True},
            selected=[],
            rates={'dev': 2, 'owner': 0},
            budget=3,
            unavailable={'dev': [0, 2]},
            ranges={'build': [1, 3]},
        )
        self.assertEqual(result['baseline'], self.c.read('host', 'release')['value'])
        self.assertEqual(result['forecast']['duration'], 5)
        self.assertEqual(result['forecast']['pessimistic'], 6)
        self.assertTrue(result['forecast']['over_budget'])
        with self.assertRaises(ValueError):
            self.p.plan('host', self.plan, rules, facts={}, selected=[], rates={}, budget=0)

    def test_relation(self):
        relation = {
            'source': anchor(self.c.read('host', 'build'), ['outcome']),
            'target': anchor(self.c.read('host', 'gate'), ['proof']),
            'kind': 'requires',
        }
        self.create('link', 'relation', relation)
        self.edit('link', {**relation, 'kind': 'verifies'})
        relation['source']['before'] = 'wrong'
        with self.assertRaises(ValueError):
            self.create('bad', 'relation', relation)

    def test_sources(self):
        doc = Structured(
            self.root / 'doc',
            create('demo', ['Title'], []),
            authorize=lambda *_: True,
            validate=lambda *_: True,
        )
        graph = ozmads_code_graph.create(
            {
                'path': 'x',
                'language': 'text',
                'parser_status': 'unsupported',
                'root': 'r',
                'nodes': {'r': {'kind': 'text', 'children': [], 'data': 'YQ=='}},
            }
        )
        target = next(iter(targets(doc.snapshot('owner'))))
        proposal = doc.propose('dev', 0, [{'target': target, 'before': 'Title', 'after': 'Published'}])
        self.assertEqual(native.accept_document(doc, 'owner', proposal)['revision'], 1)

        def swap(head, candidate):
            if graph['head'] != head:
                return False
            graph.update(candidate)
            return True

        old = graph['head']
        tree = ozmads_code_graph.current(graph)
        with self.assertRaises(ValueError):
            native.publish_graph(lambda: graph, swap, old, tree, lambda _: False)
        self.assertNotEqual(
            native.publish_graph(lambda: graph, swap, old, tree, lambda _: True)['revision'], old
        )
        path = self.root / 'inventory'
        inventory_store.init(
            path,
            {
                'devices': [
                    {'id': 1, 'name': 'pump', 'limit': 10, 'location_id': 1, 'calibration': 'private'}
                ],
                'locations': [{'id': 1, 'name': 'site'}],
            },
        )
        generation, state = inventory_store.current(path)
        updated = {**state, 'devices': [{**state['devices'][0], 'limit': 20}]}
        proposal = inventory_store.propose(generation, state, updated, 'files')
        self.assertEqual(native.publish_inventory(path, generation, [proposal])['revision'], generation + 1)
        for reader, args in [
            (native.code, [graph]),
            (native.document, [doc, 'owner']),
            (native.inventory, [self.root / 'inventory']),
        ]:
            point = native.observe(self.ledger, 'org', self.attempt, reader, *args)
            self.assertIn(point, self.ledger.impact(self.attempt))
