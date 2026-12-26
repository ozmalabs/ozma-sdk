# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_accounting import account_history
from ozma_sdk.ozmapack_plan_set import validate_plan_set
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


class HistoryAccounting(unittest.TestCase):
    def setUp(self):
        p = self.p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            old = w.put('x', b'a'*8192 + b'odd', layout='paged')
        first = Pin(p.head, 'x', 'native', old)
        with p.workspace(expected=p.head) as w:
            new = w.patch('x', 0, b'b'*8192, expected=old)
        last = Pin(p.head, 'x', 'native', new)
        p.db.execute('PRAGMA query_only=ON')
        self.a = (_leaf(b'a'*4096), LeafPlan(4096, ('old',)))
        self.b = (_leaf(b'b'*4096), LeafPlan(4096, ('new',)))
        self.t = (_leaf(b'odd'), LeafPlan(3, ('tail',), (XorGroup('g', ('l','r','p')),
                                                        XorGroup('h', ('x','y','z')))))
        self.opts = dict(expected_package=p.id, baseline_pins=[first, first], current_pins=[last],
                         entries=[self.a, self.t, self.b, self.t], scope='one', max_blocks=100,
                         max_edges=100, max_memberships=100, max_entries=4, max_locations=9,
                         max_piece_bytes=8207)

    def check(self, **changes):
        return account_history(self.p, **(self.opts | changes))

    def test_one_walk_attribution_and_changed_plan(self):
        with patch.object(coverage, 'dependencies_large', wraps=coverage.dependencies_large) as walk, \
                patch.object(self.p, 'block', wraps=self.p.block) as loads:
            r = self.check()
        self.assertEqual(walk.call_count, 1)
        self.assertEqual(loads.call_count, len(r.coverage.leaves) + len(r.coverage.branches))
        self.assertEqual((r.baseline_count, r.authority), (2, 'none'))
        self.assertEqual((r.baseline_only.locations, r.added_only.locations), (1, 1))
        self.assertEqual((r.shared.references, r.shared.locations, r.shared.piece_bytes), (3, 7, 15))
        self.assertEqual((r.shared.data0_bytes, r.shared.data1_bytes, r.shared.parity_bytes), (4, 4, 4))
        self.assertEqual((r.shared.padding_bytes, r.union.leaf_bytes, r.union.piece_bytes), (2, 8195, 8207))
        self.assertEqual(r.plan_set.references[self.t[0]], (1, 3))
        original = validate_plan_set([self.a, (self.t[0], LeafPlan(3, ('tail',)))], scope='one')
        self.assertEqual(r.union.piece_bytes - original.piece_bytes, r.added_only.piece_bytes + 12)
        with self.assertRaises(TypeError):
            r.plan_set.plans[self.a[0]] = None

    def test_limits(self):
        c = self.check().coverage
        nodes = list(c.leaves.values()) + list(c.branches.values())
        limits = dict(max_blocks=len(nodes), max_edges=sum(len(b.children) for b in nodes),
                      max_memberships=sum(len(b.references) for b in nodes), max_entries=4,
                      max_locations=9, max_piece_bytes=8207)
        self.assertEqual(self.check(**limits).coverage, c)
        for name, value in limits.items():
            for bad in (value-1, True, -1, None):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    self.check(**(limits | {name:bad}))
            opts = self.opts.copy()
            del opts[name]
            with self.assertRaises(TypeError):
                account_history(self.p, **opts)

    def test_invalid_selection_or_plan(self):
        first = self.opts['baseline_pins'][0]
        for changes in (dict(baseline_pins=[]), dict(current_pins=[]), dict(current_pins=[first]*127),
                        dict(expected_package='wrong'), dict(current_pins=[replace(first, revision='0'*64)]),
                        dict(entries=[]), dict(entries=[self.a, self.t]), dict(current_pins=[first]),
                        dict(entries=[self.a, self.t, (self.b[0], LeafPlan(4095, ('b',)))]),
                        dict(entries=[self.a, self.t, (self.b[0], LeafPlan(4096, ('old',)))]),
                        dict(entries=[self.a, self.t, self.b, (self.t[0], LeafPlan(3, ('other',)))]),
                        dict(entries=[self.a, self.b, (self.t[0], LeafPlan(3, groups=(XorGroup('x', ('a',None,'c')),)))])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.check(**changes)
        with patch.object(self.p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'local'):
            self.check()

    def test_shared_empty_leaf(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('empty', b'')
            refs = [Pin(p.head, 'empty', 'native', rev)]
            plan = LeafPlan(0, ('whole',), (XorGroup('zero', ('a','b','c')),))
            r = account_history(p, p.id, baseline_pins=refs, current_pins=refs, entries=[(_leaf(b''), plan)],
                                scope='zero', max_blocks=1, max_edges=0, max_memberships=2,
                                max_entries=1, max_locations=4, max_piece_bytes=0)
            self.assertEqual(r.shared, r.union)
            self.assertEqual((r.shared.locations, r.shared.piece_bytes, r.shared.padding_bytes), (4, 0, 0))
