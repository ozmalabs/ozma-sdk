# SPDX-License-Identifier: MIT
"""Synthetic transitions with overlapping logical IDs; no storage operations."""

from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import PAGE, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from ozma_sdk.ozmapack_transition_plans import compare_plans
from test_ozmapack_layouts import MemoryPack


def coded(n, identity, prefix):
    return LeafPlan(n, groups=(XorGroup(identity, (prefix+'0', prefix+'1', prefix+'p')),))


class Transitions(unittest.TestCase):
    def setUp(self):
        p = self.pack = MemoryPack('scope-test')
        self.addCleanup(p.close)
        page = b'A' * PAGE
        self.a, self.b = _leaf(page), _leaf(b'odd')
        with p.workspace(expected=p.head) as w:
            r = w.put('db', page + b'odd', layout='paged')
            single = w.put('page', page)
        old = Pin(p.head, 'db', 'native', r)
        with p.workspace(expected=p.head) as w:
            copy = w.clone('db', p.resolve('db'), rep='archive')
        self.later = replace(old, generation=p.head)
        with p.workspace(expected=p.head) as w:
            w.retire('db')
        self.pins = [old, Pin(p.head, 'page', 'native', single), Pin(p.head, 'db', 'archive', copy), old]
        self.replicas = [(self.a, LeafPlan(PAGE, ('A', 'B'))), (self.b, LeafPlan(3, ('C',)))]
        self.xor = [(self.a, coded(PAGE, 'one', 'a')), (self.b, coded(3, 'two', 'b'))]
        p.verify(expected=p.head)
        p.db.execute('PRAGMA query_only=ON')

    def compare(self, old, new, **overrides):
        opts = dict(expected_package=self.pack.id, scope='batch', source_pins=self.pins,
                    source_entries=old, destination_pins=self.pins, destination_entries=new)
        opts.update(overrides)
        return compare_plans(self.pack, **opts)

    def test_replicas_to_xor_and_back_shared_historical_pins(self):
        head = self.pack.head
        sql = []
        self.pack.db.set_trace_callback(sql.append)
        try:
            forward = self.compare(self.replicas + self.replicas[:1], self.xor[::-1])
            reverse = self.compare(self.xor, self.replicas)
        finally:
            self.pack.db.set_trace_callback(None)
        self.assertTrue(sql and all(s.lstrip().startswith('SELECT ') for s in sql))
        self.assertEqual(self.pack.head, head)
        self.assertFalse(forward.has_conflicts or reverse.has_conflicts)
        self.assertFalse(forward.retained or reverse.retained)
        self.assertEqual(forward.fresh, reverse.source_only)
        self.assertEqual(forward.source_only, reverse.fresh)
        self.assertEqual(set(forward.source_only), {'A', 'B', 'C'})
        self.assertEqual(len(forward.fresh), 6)
        self.assertEqual(forward.fresh['bp'].length, 2)
        self.assertEqual(forward.source.plan_entries[self.a], (0, 2))
        self.assertEqual(forward.destination.plan_entries[self.a], (1,))
        for coverage in (forward.source, forward.destination):
            self.assertEqual(coverage.leaves[self.a].references, (0, 1, 2, 3))
            self.assertEqual(coverage.leaves[self.b].references, (0, 2, 3))
            self.assertEqual(coverage.roots[1], self.a)
            self.assertEqual(coverage.pins, tuple(self.pins))
        with self.assertRaises(TypeError):
            forward.fresh['new'] = None

    def test_partial_overlap_and_replica_reordering(self):
        old = [(self.a, LeafPlan(PAGE, ('A','B'), self.xor[0][1].groups)), self.replicas[1]]
        new = [(self.a, LeafPlan(PAGE, ('B','A'), (XorGroup('one', ('a0','fresh','ap')),))),
               (self.b, LeafPlan(3, ('D',)))]
        result = self.compare(old, new)
        self.assertFalse(result.has_conflicts)
        self.assertEqual(set(result.retained), {'A','B','a0','ap'})
        self.assertEqual(set(result.source_only), {'a1','C'})
        self.assertEqual(set(result.fresh), {'fresh','D'})
        self.assertEqual(result.retained['ap'].role, 'parity')
        self.assertEqual(result.fresh['fresh'].role, 'data1')

    def test_destructive_role_and_digest_changes(self):
        new = [(self.a, LeafPlan(PAGE, ('C',), (XorGroup('g', ('B','q','A')),))),
               (self.b, LeafPlan(3, ('fresh',)))]
        for before, after in ((self.replicas,new), (new,self.replicas)):
            result = self.compare(before, after)
            self.assertTrue(result.has_conflicts)
            self.assertEqual(set(result.conflicts), {'A','B','C'})
            self.assertFalse(result.retained)
            self.assertNotEqual(result.conflicts['C'][0].digest, result.conflicts['C'][1].digest)
            self.assertEqual({p.role for p in result.conflicts['A']}, {'replica','parity'})
            self.assertEqual({p.role for p in result.conflicts['B']}, {'replica','data0'})

    def test_changed_slot_or_group_even_at_equal_width(self):
        new = [(self.a, LeafPlan(PAGE, groups=(XorGroup('one', ('ap','a0','a1')),))),
               (self.b, coded(3, 'replacement', 'b'))]
        result = self.compare(self.xor, new)
        self.assertEqual(set(result.conflicts), {'a0','a1','ap','b0','b1','bp'})
        self.assertEqual([p.role for p in result.conflicts['a0']], ['data0','data1'])
        self.assertEqual([p.group for p in result.conflicts['bp']], ['two','replacement'])
        self.assertFalse(result.fresh or result.retained or result.source_only)

    def test_group_reassigned_with_disjoint_locations(self):
        new = [(self.a, coded(PAGE, 'two', 'x')), (self.b, coded(3, 'one', 'y'))]
        result = self.compare(self.xor, new)
        self.assertTrue(result.has_conflicts)
        self.assertFalse(result.conflicts)
        self.assertEqual(result.group_conflicts, {'one': (self.a,self.b), 'two': (self.b,self.a)})
        self.assertEqual(len(result.fresh), 6)

    def test_complete_partition_in_one_mixed_transition(self):
        new = [(self.a, LeafPlan(PAGE, ('A',), (XorGroup('g', ('B','new1','new2')),))),
               (self.b, LeafPlan(3, ('new3',)))]
        result = self.compare(self.replicas, new)
        self.assertEqual(set(result.retained), {'A'})
        self.assertEqual(set(result.fresh), {'new1', 'new2', 'new3'})
        self.assertEqual(set(result.source_only), {'C'})
        self.assertEqual(set(result.conflicts), {'B'})
        for side, delta in ((result.source, result.source_only), (result.destination, result.fresh)):
            self.assertEqual(side.leaves[result.conflicts['B'][0].digest].references, (0, 1, 2, 3))
            self.assertEqual(len(delta) + len(result.retained) + len(result.conflicts),
                             3 if side is result.source else 5)

    def test_inexact_or_invalid_either_side(self):
        for bad in ([], self.xor[:1], self.xor + [(_leaf(b'extra'), LeafPlan(5, ('Z',)))],
                    [self.xor[0], (self.b, LeafPlan(4, ('Z',)))],
                    [self.xor[0], (self.b, LeafPlan(3, ('ap',)))],
                    [self.xor[0], (self.b, LeafPlan(3, groups=(XorGroup('x', ('x','y',None)),)))],
                    self.xor + self.replicas[:1], self.xor * 4097, dict(self.xor)):
            for pair in ((bad,self.replicas), (self.replicas,bad)):
                with self.assertRaises(ValueError):
                    self.compare(*pair)

    def test_changed_selection_even_when_revision_or_bytes_match(self):
        old = self.pins[0]
        self.assertEqual(self.later.revision, old.revision)
        for pins in ([self.later] + self.pins[1:], self.pins[:-1], self.pins[::-1],
                     [self.pins[2]] + self.pins[1:], [replace(old, revision='0'*64)] + self.pins[1:]):
            with patch.object(self.pack, 'resolve', side_effect=AssertionError), \
                    self.assertRaisesRegex(ValueError, 'pins differ'):
                self.compare(self.xor, self.replicas, destination_pins=pins)
        stale = [replace(old, revision='0'*64)]
        with self.assertRaisesRegex(ValueError, 'revision mismatch'):
            self.compare(self.xor, self.replicas, source_pins=stale, destination_pins=stale)
        with self.assertRaises(ValueError):
            self.compare(self.xor, self.replicas, expected_package='other')
        with self.assertRaises(ValueError):
            self.compare(self.xor, self.replicas, scope='')
        with patch.object(self.pack, 'blocks', self.fail), self.assertRaises(ValueError):
            self.compare(self.xor, self.replicas)


if __name__ == '__main__':
    unittest.main()
