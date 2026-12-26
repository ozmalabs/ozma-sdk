# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import ozmapack_plan_coverage as coverage
from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_history_plan_delta import history_plan_delta
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


def coded(name, *slots):
    return LeafPlan(3, groups=(XorGroup(name, slots),))


class Delta(unittest.TestCase):
    def setUp(self):
        p = self.p = MemoryPack()
        self.addCleanup(p.close)
        with p.workspace(expected=p.head) as w:
            rev = w.put('x', b'odd')
        self.old = Pin(p.head, 'x', 'native', rev)
        with p.workspace(expected=p.head) as w:
            rev = w.patch('x', 0, b'new', expected=rev)
        self.new = Pin(p.head, 'x', 'native', rev)
        p.db.execute('PRAGMA query_only=ON')
        self.a, self.b = _leaf(b'odd'), _leaf(b'new')
        self.opts = dict(scope='trial', baseline_pins=[self.old], current_pins=[self.old, self.new],
                         baseline_entries=[(self.a, LeafPlan(3, ('original',)))],
                         union_entries=[(self.a, coded('g','l','r','p')), (self.b, LeafPlan(3, ('fresh',)))],
                         max_blocks=2, max_edges=0, max_memberships=3, max_entries=2,
                         max_locations=4, max_piece_bytes=9, max_staged_bytes=9)

    def delta(self, **changes):
        return history_plan_delta(self.p, self.p.id, **(self.opts | changes))

    def test_odd_replacement_and_removal(self):
        with patch.object(coverage, 'dependencies_large', wraps=coverage.dependencies_large) as walk, \
                patch.object(self.p, 'block', wraps=self.p.block) as reads:
            d = self.delta()
        self.assertEqual((walk.call_count, reads.call_count), (1, 2))
        self.assertEqual((d.history.shared.padding_bytes, d.shared.staged_bytes, d.shared.removed_bytes), (1,6,3))
        self.assertEqual((d.added_only.staged_bytes, d.total.staged_bytes, d.total.net_bytes), (3,9,6))
        self.assertEqual(set(d.source_only), {'original'})
        self.assertEqual(d.authority, 'none')
        with self.assertRaises(TypeError):
            d.fresh['x'] = None
        with self.assertRaisesRegex(ValueError, 'staged byte limit'):
            self.delta(max_staged_bytes=6)
        moved = self.delta(current_pins=[self.new])
        self.assertEqual(moved.baseline_only, d.shared)
        self.assertEqual(moved.shared.staged_locations, 0)

    def test_equal_size_relocation_and_negative_net(self):
        before = [(self.a, coded('g','l','r','p'))]
        after = [(self.a, coded('g','l','r','next'))]
        d = self.delta(current_pins=[self.old], baseline_entries=before, union_entries=after, max_staged_bytes=2)
        self.assertEqual((d.total.staged_bytes, d.total.removed_bytes, d.total.net_bytes), (2,2,0))
        self.assertEqual(set(d.retained), {'l','r'})
        with self.assertRaisesRegex(ValueError, 'staged byte limit'):
            self.delta(current_pins=[self.old], baseline_entries=before, union_entries=after, max_staged_bytes=1)
        d = self.delta(current_pins=[self.old], baseline_entries=before, union_entries=[(self.a, LeafPlan(3, ('x',)))])
        self.assertEqual((d.total.staged_bytes, d.total.removed_bytes, d.total.net_bytes), (3,6,-3))
        same = self.delta(current_pins=[self.old], baseline_entries=before*2, union_entries=before, max_staged_bytes=0)
        self.assertEqual((len(same.retained), same.total.net_bytes), (3,0))

    def test_cross_generation_reuse_and_swaps(self):
        before = [(self.a, coded('g','l','r','p'))]
        for a,b in ((coded('g','p','r','l'), LeafPlan(3, ('x',))),
                    (LeafPlan(3, ('x',)), LeafPlan(3, ('l',))),
                    (LeafPlan(3, ('x',)), coded('g','a','b','c'))):
            with self.assertRaisesRegex(ValueError, 'conflicting piece'):
                self.delta(baseline_entries=before, union_entries=[(self.a,a),(self.b,b)])
        with self.assertRaisesRegex(ValueError, 'conflicting piece'):
            self.delta(baseline_pins=[self.old,self.new], max_memberships=4,
                       baseline_entries=[(self.a, LeafPlan(3, ('a',))), (self.b, LeafPlan(3, ('b',)))],
                       union_entries=[(self.a, LeafPlan(3, ('b',))), (self.b, LeafPlan(3, ('a',)))])

    def test_exactness_and_limits(self):
        for key in ('max_blocks','max_memberships','max_entries','max_locations','max_piece_bytes','max_staged_bytes'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.delta(**{key:self.opts[key]-1})
        for n in (True, None, -1, CHUNK*65536+1):
            with self.assertRaises(ValueError):
                self.delta(max_staged_bytes=n)
        for entries in ([], [(self.b, LeafPlan(3, ('b',)))], [(self.a, LeafPlan(2, ('a',)))],
                        [(self.a, coded('g','l',None,'p'))], self.opts['baseline_entries']+[(self.b, LeafPlan(3, ('b',)))]):
            with self.assertRaises(ValueError):
                self.delta(baseline_entries=entries)
        with self.assertRaisesRegex(ValueError, 'exact plan coverage'):
            self.delta(union_entries=self.opts['union_entries'][1:])

    def test_limits_apply_to_larger_baseline_before_dedup(self):
        before = [(self.a, coded('g','l','r','p'))] * 2
        opts = dict(current_pins=[self.old], baseline_entries=before,
                    union_entries=[(self.a, LeafPlan(3, ('only',)))],
                    max_entries=2, max_locations=3, max_piece_bytes=6, max_staged_bytes=3)
        self.assertEqual(self.delta(**opts).total.net_bytes, -3)
        with patch.object(self.p, 'block', side_effect=AssertionError('unexpected catalog read')):
            for name in ('max_entries','max_locations','max_piece_bytes'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.delta(**(opts | {name:opts[name]-1}))

    def test_hidden_stream_expansion(self):
        with MemoryPack() as p:
            data = b'a'*CHUNK
            with p.workspace(expected=p.head) as w:
                rev = w.put('stream', data)
            pin = Pin(p.head, 'stream', 'native', rev)
            base = LeafPlan(CHUNK, ('a','b'))
            expanded = LeafPlan(CHUNK, base.copies, (XorGroup('g', ('l','r','p')),))
            d = history_plan_delta(p, p.id, scope='test', baseline_pins=[pin], current_pins=[pin],
                                   baseline_entries=[(_leaf(data),base)], union_entries=[(_leaf(data),expanded)],
                                   max_blocks=1, max_edges=0, max_memberships=2, max_entries=1,
                                   max_locations=5, max_piece_bytes=229376, max_staged_bytes=98304)
            self.assertEqual((d.added_only.staged_bytes, d.shared.staged_bytes, d.total.net_bytes), (0,98304,98304))
