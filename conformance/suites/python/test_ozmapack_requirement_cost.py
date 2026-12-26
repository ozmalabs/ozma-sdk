# SPDX-License-Identifier: MIT
"""Check scalar counts against actual project output and large arithmetic fixtures."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirement_cost import requirement_cost
from ozma_sdk.ozmapack_requirements import Request, Requirement, project
from test_ozmapack_layouts import MemoryPack


CAP = dict(max_blocks=32768, max_edges=262144, max_memberships=262144,
           max_scope_rows=524288, max_cache_indexes=4194304,
           max_survival_occurrences=4194304, max_survival_labels=67108864)


def tree(p, leaves):
    with p.workspace(expected=p.head) as w:
        nodes = [w._store(i.to_bytes(4, 'big')) for i in range(leaves)]
        height = 0
        while len(nodes) > 1:
            nodes = [w._store(None, nodes[i:i+64]) for i in range(0, len(nodes), 64)]
            height += 1
        rev = w._revision('tree', 'native', 'bytes', '{}', (*nodes[0], height))
    p.verify(expected=p.head)
    p.db.execute('PRAGMA query_only=ON')
    return Pin(p.head, 'tree', 'native', rev)


class Cost(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        self.scopes = ('ram', 'disk', 'other')

    def cost(self, requests, **changes):
        return requirement_cost(self.p, self.p.id, requests, scopes=self.scopes, **(CAP | changes))

    def compare(self, requests):
        actual = project(self.p, self.p.id, requests, scopes=self.scopes)
        pins = actual['pins']
        blocks = actual['blocks'].values()
        cache = [row for b in blocks for row in b['cache'].values()]
        scenarios = [row for b in blocks for row in b['survival']]
        raw = [s for p in pins if p['requirement'] for _ in p['blocks'] for s in p['requirement']['survive']]
        cost = self.cost(requests)
        self.assertEqual(cost.package_id, actual['package_id'])
        self.assertEqual(cost.requests, tuple(requests))
        self.assertEqual(cost.roots, tuple(p['root'] for p in pins))
        self.assertEqual(cost.scopes, actual['cache_scopes'])
        self.assertEqual(cost.authority, 'none')
        self.assertEqual(cost.blocks, len(blocks))
        self.assertEqual(cost.memberships, sum(len(p['blocks']) for p in pins))
        self.assertEqual(cost.memberships, sum(len(b['references']) for b in blocks))
        self.assertEqual(cost.leaf_memberships, sum(len(b['references']) for b in blocks if b['kind']=='leaf'))
        self.assertEqual(len(cost.roots), sum(len(b['root_for']) for b in blocks))
        self.assertEqual(cost.scope_rows, len(cache))
        self.assertEqual(cost.cache_indexes, sum(len(r[k]) for r in cache for k in ('allow','deny','unspecified')))
        self.assertEqual(cost.survival_occurrences, len(raw))
        self.assertEqual(cost.survival_labels, sum(map(len, raw)))
        self.assertEqual(cost.requested_by_indexes, sum(len(r['requested_by']) for r in scenarios))
        self.assertEqual(cost.survival_rows, len(scenarios))
        self.assertEqual(cost.emitted_labels, sum(len(r['simultaneous_losses']) for r in scenarios))
        self.assertEqual(cost.unspecified_indexes, sum(len(b['survival_unspecified']) for b in blocks))
        self.assertEqual(cost.restriction_indexes, sum(len(b['durable_restriction_sources']) for b in blocks))
        return cost

    def test_shared_history_and_canonical_scenarios(self):
        p = self.p
        with p.workspace(expected=p.head) as w:
            rev = w.put('db', b'a'*8192, layout='paged')
            other = w.put('page', b'a'*4096, layout='grouped')
        old = Pin(p.head, 'db', 'native', rev)
        with p.workspace(expected=p.head) as w:
            new = w.patch('db', 0, b'X', expected=rev)
        pins = [old, old, Pin(p.head, 'db', 'native', new), Pin(p.head, 'page', 'native', other), old]
        rules = [Requirement('a', (('z','a'), ('a','z'), ('c',)), (('ram','allow'),), ('east',)),
                 Requirement('b', (('a','z'),), (('ram','deny'),), ('west',)),
                 Requirement('c', (('c',), ('d',)), ()), Requirement('d', (), ()), None]
        items = [Request(pin, rule) for pin, rule in zip(pins, rules)]
        p.db.execute('PRAGMA query_only=ON')
        cost = self.compare(items)
        self.assertGreater(cost.survival_occurrences, cost.requested_by_indexes)
        self.assertGreater(cost.requested_by_indexes, cost.survival_rows)
        self.assertGreater(cost.survival_labels, cost.emitted_labels)
        self.compare(items[::-1])
        self.compare([items[-1]]*3)
        exact = dict(max_blocks=cost.blocks, max_edges=cost.edges, max_memberships=cost.memberships,
                     max_scope_rows=cost.scope_rows, max_cache_indexes=cost.cache_indexes,
                     max_survival_occurrences=cost.survival_occurrences, max_survival_labels=cost.survival_labels)
        self.assertEqual(cost, self.cost(items, **exact))
        for name, value in exact.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'limit'):
                self.cost(items, **(exact | {name: value-1}))

    def test_large_distinct_tree(self):
        ref = tree(self.p, 8064)
        items = [Request(ref, None)]
        with self.assertRaisesRegex(ValueError, 'dependency block limit'):
            project(self.p, self.p.id, items, scopes=self.scopes)
        with patch('ozma_sdk.ozmapack_requirements._summarize', side_effect=AssertionError):
            c = self.cost(items, max_survival_occurrences=0, max_survival_labels=0)
        self.assertEqual((c.blocks, c.edges, c.memberships, c.leaf_memberships), (8193,8192,8193,8064))
        self.assertEqual((c.scope_rows, c.cache_indexes, c.unspecified_indexes), (24579,24579,8193))

    def test_full_memberships_without_expansion(self):
        ref = tree(self.p, 2015)
        self.scopes = tuple(str(i) for i in range(16))
        clauses = tuple(tuple(f'{i}-{j}' for j in range(16)) for i in range(16))
        items = [Request(ref, Requirement(str(i), clauses, ())) for i in range(128)]
        with patch('ozma_sdk.ozmapack_requirements._summarize', side_effect=AssertionError):
            c = self.cost(items)
            with self.assertRaisesRegex(ValueError, 'survival label limit'):
                self.cost(items, max_survival_labels=67108863)
        self.assertEqual((c.blocks, c.memberships, c.scope_rows), (2048,262144,32768))
        self.assertEqual((c.cache_indexes, c.survival_occurrences, c.requested_by_indexes), (4194304,)*3)
        self.assertEqual((c.survival_labels, c.survival_rows, c.emitted_labels), (67108864,32768,524288))

    def test_validation_before_block_reads(self):
        ref = tree(self.p, 1)
        item = Request(ref, Requirement('a', (), ()))
        with patch.object(self.p, 'block', side_effect=AssertionError):
            for name, cap in CAP.items():
                limits = CAP.copy()
                del limits[name]
                with self.assertRaises(TypeError):
                    requirement_cost(self.p, self.p.id, [item], scopes=self.scopes, **limits)
                for bad in (True, -1, None, cap+1):
                    with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                        self.cost([item], **{name:bad})
            for items in ([], [item,item], [Request(ref,None)]*129,
                          [Request(ref, Requirement('x', (('a','a'),), ()))],
                          [Request(replace(ref, revision='0'*64), None)]):
                with self.assertRaises(ValueError):
                    self.cost(items)
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                requirement_cost(self.p, 'other', [item], scopes=self.scopes, **CAP)
            with patch.object(self.p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'local'):
                self.cost([item])
