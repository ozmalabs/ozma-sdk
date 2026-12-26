# SPDX-License-Identifier: MIT
"""Single-walk, whole-selection requirement projection."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk import ozmapack_requirement_cost as costs
from ozma_sdk import ozmapack_requirements as rules
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirements import Request, Requirement, project, project_large
from test_ozmapack_layouts import MemoryPack
from test_ozmapack_requirement_cost import CAP, tree


PILOT = dict(max_blocks=12288, max_edges=131072, max_memberships=32768,
             max_scope_rows=16384, max_cache_indexes=65536,
             max_survival_occurrences=16384, max_survival_labels=65536)


class LargeRequirements(unittest.TestCase):
    def setUp(self):
        self.p = MemoryPack()
        self.addCleanup(self.p.close)
        self.scopes = ('ram',)

    def large(self, items, **changes):
        return project_large(self.p, self.p.id, items, scopes=self.scopes, **(PILOT | changes))

    def test_lean_large_tree_walked_once(self):
        p = self.p
        ref = tree(p, 8064)
        items = [Request(ref, Requirement('lean', (), (('ram', 'allow'),)))]
        with self.assertRaisesRegex(ValueError, 'dependency block limit'):
            project(p, p.id, items, scopes=self.scopes)
        loads = []
        block = p.block

        def counted(key):
            loads.append(key)
            return block(key)

        with patch.object(p, 'block', counted), patch.object(rules, 'dependencies', side_effect=AssertionError), \
                patch.object(costs, 'dependencies_large', wraps=costs.dependencies_large) as walk, \
                patch.object(costs, '_validated_requests', wraps=costs._validated_requests) as validate:
            result = self.large(items, max_blocks=8193, max_edges=8192, max_memberships=8193,
                                max_scope_rows=8193, max_cache_indexes=8193,
                                max_survival_occurrences=0, max_survival_labels=0)
        self.assertEqual((walk.call_count, validate.call_count), (1, 1))
        self.assertEqual(len(loads), 8193)
        self.assertEqual(set(loads), set(result['blocks']))
        self.assertEqual(len(result['pins'][0]['blocks']), 8193)
        self.assertEqual(sum(b['kind'] == 'leaf' for b in result['blocks'].values()), 8064)
        self.assertTrue(all(b['cache']['ram']['allow'] == [0] for b in result['blocks'].values()))
        self.assertEqual(result['authority'], 'none')

    def test_shared_history_equivalence_freshness_and_one_short(self):
        p = self.p
        with p.workspace(expected=p.head) as w:
            first = w.put('db', b'a'*8192, layout='paged')
            alias = w.put('page', b'a'*4096, layout='grouped')
        old = Pin(p.head, 'db', 'native', first)
        with p.workspace(expected=p.head) as w:
            new = w.patch('db', 0, b'X', expected=first)
        p.db.execute('PRAGMA query_only=ON')
        self.scopes = ('ram', 'disk', 'other')
        items = [Request(old, Requirement('a', (('x','y'), ('y','x')), (('ram','allow'),), ('east',))),
                 Request(old, Requirement('b', (('x','y'),), (('ram','deny'),), ('west',))),
                 Request(Pin(p.head,'db','native',new), Requirement('c', (('z',),), ())),
                 Request(Pin(p.head,'page','native',alias), None), Request(old, None)]
        expected = project(p, p.id, items, scopes=self.scopes)
        cost = costs.requirement_cost(p, p.id, items, scopes=self.scopes, **CAP)
        exact = dict(max_blocks=cost.blocks, max_edges=cost.edges, max_memberships=cost.memberships,
                     max_scope_rows=cost.scope_rows, max_cache_indexes=cost.cache_indexes,
                     max_survival_occurrences=cost.survival_occurrences, max_survival_labels=cost.survival_labels)
        with patch.object(costs, 'dependencies_large', wraps=costs.dependencies_large) as walk:
            result = self.large(items, **exact)
            self.assertEqual(result, expected)
            result['blocks'].clear()
            self.assertEqual(self.large(items, **exact), expected)
            self.assertEqual(walk.call_count, 2)
        with patch.object(rules, '_report', side_effect=AssertionError('partial report')):
            for name, value in exact.items():
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'limit'):
                    self.large(items, **(exact | {name: value-1}))

    def test_four_summary_ceilings_together(self):
        ref = tree(self.p, 2015)
        self.scopes = tuple(str(i) for i in range(8))
        items = []
        for owner in range(4):
            clauses = tuple(tuple(f'{owner}-{i}-{j}' for j in range(4)) for i in range(2))
            items.append(Request(ref, Requirement(str(owner), clauses, ())))
        result = self.large(items)
        blocks = result['blocks'].values()
        self.assertEqual(sum(len(b['cache']) for b in blocks), 16384)
        self.assertEqual(sum(len(c['unspecified']) for b in blocks for c in b['cache'].values()), 65536)
        self.assertEqual(sum(len(b['survival']) for b in blocks), 16384)
        self.assertEqual(sum(len(s['simultaneous_losses']) for b in blocks for s in b['survival']), 65536)

    def test_rich_selection_countable_but_no_expansion(self):
        ref = tree(self.p, 2015)  # 2048 blocks
        with patch.object(rules, 'asdict', side_effect=AssertionError('partial pin')), \
                patch.object(rules, '_summarize', side_effect=AssertionError('partial block')):
            for owners, scopes, clauses, width, error in (
                    (1, 9, 0, 0, 'scope row'), (5, 8, 0, 0, 'cache index'),
                    (1, 1, 16, 1, 'survival occurrence'), (1, 1, 3, 16, 'survival label')):
                self.scopes = tuple(str(i) for i in range(scopes))
                losses = tuple(tuple(f'{i}-{j}' for j in range(width)) for i in range(clauses))
                items = [Request(ref, Requirement(str(i), losses, ())) for i in range(owners)]
                cost = costs.requirement_cost(self.p, self.p.id, items, scopes=self.scopes, **CAP)
                self.assertEqual(cost.memberships, 2048*owners)
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error+' limit'):
                    self.large(items)

    def test_limits_and_selection_validation(self):
        p = self.p
        ref = tree(p, 1)
        item = Request(ref, Requirement('a', (), ()))
        with patch.object(p, 'block', side_effect=AssertionError('unexpected read')):
            for name, cap in PILOT.items():
                limits = PILOT.copy()
                del limits[name]
                with self.assertRaises(TypeError):
                    project_large(p, p.id, [item], scopes=self.scopes, **limits)
                for value in (None, True, -1, cap+1):
                    with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, 'projection limit'):
                        self.large([item], **{name:value})
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                project_large(p, 'other', [item], scopes=self.scopes, **PILOT)
            for items in ([], [item, item], [Request(replace(ref, revision='0'*64), None)]):
                with self.assertRaises(ValueError):
                    self.large(items)
            with patch.object(p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'local'):
                self.large([item])
