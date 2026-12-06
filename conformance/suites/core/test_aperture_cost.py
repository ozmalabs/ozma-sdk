# SPDX-License-Identifier: MIT
"""Controlled graph-visit measurement for one indexed admission policy."""
from collections import Counter, defaultdict
import unittest


class IndexedFixture:
    def __init__(self, unrelated):
        self.graph = {f'other:{i}': True for i in range(unrelated)}
        self.graph.update(grant=True, link=True)
        self.users = defaultdict(set)
        self.active = {}
        self.cost = Counter()

    def establish(self, target, required):
        for dep in self.graph:
            self.cost['discovery'] += 1
            if dep in required:
                self.users[dep].add(target)
                self.cost['index'] += 1
        self.active[target] = all(self.graph.get(dep, False) for dep in required)

    def dispatch(self, target):
        self.cost['dispatch'] += 1
        return self.active[target]

    def revoke(self, dep):
        self.graph[dep] = False
        for target in self.users[dep]:
            self.cost['invalidate'] += 1
            self.active[target] = False


class ApertureCost(unittest.TestCase):
    def test_fixed_workload_and_relevant_revocation(self):
        for unrelated in (1, 10_000):
            model = IndexedFixture(unrelated)
            model.establish('session', {'grant', 'link'})
            model.revoke('other:0')
            for _ in range(100):
                self.assertTrue(model.dispatch('session'))
            self.assertEqual(model.cost['invalidate'], 0)
            model.revoke('grant')
            self.assertFalse(model.dispatch('session'))
            self.assertEqual(dict(model.cost), dict(discovery=unrelated + 2, index=2,
                                                    dispatch=101, invalidate=1))
