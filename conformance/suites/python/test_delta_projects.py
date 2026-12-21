# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.ozma_delta import Changes, Ledger, MetaChanges, Projects


def node(*parents):
    return {'assignee': 'worker', 'capability': 'write', 'duration': 2, 'parents': list(parents)}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / 'project')
        self.c = Changes(self.ledger, 'org', authorize=lambda *_: True, admit=lambda *_: True)
        self.c.create('host', 'policy', 'policy', {'reviewers': ['owner'], 'quorum': 1})
        self.proofs = set()
        self.p = Projects(self.c, verify=lambda r, a, e: (r['point'], a, e) in self.proofs)
        for name in ('a', 'b', 'c'):
            self.c.create('host', name, 'request', {'outcome': name, 'contract': 'test'}, policy='policy')
        self.plan = {'title': 'Example', 'nodes': {'a': node(), 'b': node(), 'c': node('a', 'b')}}
        self.value = self.p.baseline('host', self.plan)
        self.base = self.c.create('host', 'release', 'project', self.value, policy='policy')

    def finish(self, name):
        realization = self.ledger.append('work', 'artifact', name)
        attempt = self.p.realize('worker', 'release', self.base, name, realization)
        proof = self.ledger.append('work', 'result', name, parents=[attempt])
        with self.assertRaises(ValueError):
            self.p.satisfy('owner', 'release', self.base, name, attempt, proof)
        self.proofs.add((self.value['pins'][name], attempt, proof))
        return self.p.satisfy('owner', 'release', self.base, name, attempt, proof)

    def test_progress_and_rebaseline(self):
        view = self.p.view('host', 'release')
        self.assertEqual(view['schedule']['duration'], 4)
        self.assertEqual(view['forecast']['duration'], 6)
        self.assertEqual(view['forecast']['delayed'], ['b'])
        with self.assertRaises(ValueError):
            self.p.realize('worker', 'release', self.base, 'c', self.base)
        first = self.finish('a')
        self.finish('b')
        self.assertEqual(self.p.view('host', 'release')['board']['columns']['ready'], ['c'])
        self.assertIn(self.finish('c'), self.ledger.impact(first))
        self.plan['nodes']['c']['duration'] = 0
        amendment = self.c.propose(
            'host', 'amend', 'release', self.base, 'New milestone', self.p.baseline('host', self.plan)
        )
        self.c.review('owner', 'amend', amendment, True)
        self.assertEqual(self.p.view('host', 'release')['results'], {})
        self.assertEqual(len(self.p.view('host', 'release', point=self.base)['results']), 3)
        with self.assertRaises(ValueError):
            self.p.realize('worker', 'release', self.base, 'a', first)

    def test_rollup_and_containment(self):
        meta = MetaChanges(self.ledger, 'requests', authorize=lambda *_: True)
        self.p.rollup('host', 'release', self.base, meta, 'PR')
        self.assertEqual(
            set(meta.inspect('owner', 'PR')['leaves']), {self.base, *self.value['pins'].values()}
        )
        parent = self.p.baseline('host', {'title': 'Programme', 'nodes': {'release': node()}})
        parent_point = self.c.create('host', 'parent', 'project', parent, policy='policy')
        with self.assertRaisesRegex(ValueError, 'subproject incomplete'):
            self.p.realize('worker', 'parent', parent_point, 'release', self.base)
        recursive = self.p.baseline('host', {'title': 'loop', 'nodes': {'parent': node()}})
        with self.assertRaises(ValueError):
            self.c.propose('host', 'cycle', 'release', self.base, 'loop', recursive)
        for node_id in ('a', 'b', 'c'):
            self.finish(node_id)
        attempt = self.p.realize('worker', 'parent', parent_point, 'release', self.base)
        receipt = self.ledger.append('work', 'observation', 'complete', parents=[attempt])
        self.proofs.add((self.base, attempt, receipt))
        self.p.satisfy('owner', 'parent', parent_point, 'release', attempt, receipt)
        self.assertEqual(self.p.view('owner', 'parent')['board']['columns']['satisfied'], ['release'])

    def test_invalid_edges(self):
        self.plan['nodes']['a']['parents'] = ['c']
        with self.assertRaises(ValueError):
            self.p.baseline('host', self.plan)

    def test_handler_is_not_completion(self):
        sent = []

        def send(attempt, pinned, reference):
            sent.append((attempt, pinned['point'], reference))

        handlers = {'write': send}
        with self.assertRaises(PermissionError):
            self.p.dispatch('other', 'release', self.base, 'a', self.base, handlers)
        attempt = self.p.dispatch('worker', 'release', self.base, 'a', self.base, handlers)
        self.assertEqual(sent, [(attempt, self.value['pins']['a'], self.base)])
        self.assertEqual(self.p.view('host', 'release')['results'], {})

    def test_alternative_requires_own_evidence(self):
        artifact = self.ledger.append('provider', 'input', 'before')
        first = self.p.realize('worker', 'release', self.base, 'a', artifact)
        other = self.ledger.append('provider', 'input', 'alternative')
        second = self.p.realize('worker', 'release', self.base, 'a', other)
        receipt = self.ledger.append('provider', 'observed', 'after', parents=[second])
        for evidence in (artifact, receipt):
            self.proofs.add((self.value['pins']['a'], first, evidence))
            with self.assertRaises(ValueError):
                self.p.satisfy('owner', 'release', self.base, 'a', first, evidence)
        with self.assertRaises(PermissionError):
            self.p.satisfy('worker', 'release', self.base, 'a', second, receipt)
        self.proofs.add((self.value['pins']['a'], second, receipt))
        self.p.satisfy('owner', 'release', self.base, 'a', second, receipt)
        with self.assertRaises(ValueError):
            self.p.satisfy('owner', 'release', self.base, 'a', second, receipt)
