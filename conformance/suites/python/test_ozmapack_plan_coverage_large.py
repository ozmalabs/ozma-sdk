# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_coverage import plan_coverage, plan_coverage_large
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup
from test_ozmapack_layouts import MemoryPack


CAP = dict(max_blocks=32768, max_edges=262144, max_memberships=262144)


class LargeCoverage(unittest.TestCase):
    def setUp(self):
        self.p = p = self.enterContext(MemoryPack())
        with p.workspace(expected=p.head) as w:
            rev = w.put('x', b'a', layout='grouped')
        old = Pin(p.head, 'x', 'native', rev)
        with p.workspace(expected=p.head) as w:
            rev = w.put('x', b'b', layout='grouped')
        self.pins = (old, replace(old, generation=p.head, revision=rev), old)
        self.a = (_leaf(b'a'), LeafPlan(1, ('A',)))
        self.b = (_leaf(b'b'), LeafPlan(1, ('B',)))

    def compare(self, entries):
        args = self.p, self.p.id, self.pins, entries
        actual = plan_coverage_large(*args, scope='one', **CAP)
        self.assertEqual(actual, plan_coverage(*args, scope='one'))
        return actual

    def test_history_indexes_and_diagnostics(self):
        result = self.compare([self.b, self.a, self.b])
        self.assertTrue(result.exact)
        self.assertEqual(result.leaves[self.a[0]].references, (0, 2))
        self.assertEqual(result.plan_entries[self.b[0]], (0, 2))
        self.assertEqual(self.compare([]).missing, (self.a[0], self.b[0]))
        extra = _leaf(b'c')
        bad = self.compare([(self.a[0], LeafPlan(2, ('A',))), (extra, LeafPlan(1, ('C',)))])
        self.assertFalse(bad.exact)
        self.assertEqual(bad.missing, (self.b[0],))
        self.assertEqual(bad.extra, (extra,))
        self.assertEqual(bad.mismatched, {self.a[0]: (1, 2)})

    def test_mandatory_limits_and_scope(self):
        args = self.p, self.p.id, self.pins, []
        for key, value in CAP.items():
            options = CAP.copy()
            del options[key]
            with self.assertRaises(TypeError):
                plan_coverage_large(*args, scope='one', **options)
            for bad in (False, -1, value+1):
                with self.assertRaisesRegex(ValueError, 'invalid dependency limit'):
                    plan_coverage_large(*args, scope='one', **(CAP | {key: bad}))
        with self.assertRaisesRegex(ValueError, 'wrong package'):
            plan_coverage_large(self.p, 'other', self.pins, [], scope='one', **CAP)
        with self.assertRaisesRegex(ValueError, 'invalid location'):
            plan_coverage_large(*args, scope='', **CAP)
        with self.assertRaisesRegex(ValueError, 'revision mismatch'):
            plan_coverage_large(self.p, self.p.id, [replace(self.pins[0], revision='0'*64)], [],
                                scope='one', **CAP)

    def test_whole_set_checks_before_inventory(self):
        def coded(key, prefix):
            group = XorGroup('same', tuple(prefix + str(i) for i in range(3)))
            return key, LeafPlan(1, groups=(group,))

        cases = [([self.a]*8193, 'invalid plan entry count'),
                 ([(self.a[0], LeafPlan(1, tuple(map(str, range(33)))))], 'oversized'),
                 ([self.a, (self.b[0], self.a[1])], 'reused piece location'),
                 ([self.a, (self.a[0], self.b[1])], 'conflicting shared leaf'),
                 ([coded(self.a[0], 'a'), coded(self.b[0], 'b')], 'reused coding group')]
        with patch.object(self.p, 'block', side_effect=AssertionError('early inventory')):
            for entries, reason in cases:
                with self.assertRaisesRegex(ValueError, reason):
                    plan_coverage_large(self.p, self.p.id, self.pins, entries, scope='one', **CAP)

    def test_total_location_limit(self):
        entries = [(f'{i:064x}', LeafPlan(1, tuple(f'{i}:{j}' for j in range(32))))
                   for i in range(2048)]
        self.assertEqual(len(self.compare(entries).extra), 2048)
        with self.assertRaisesRegex(ValueError, 'location limit exceeded'):
            plan_coverage_large(self.p, self.p.id, self.pins, entries+[self.a], scope='one', **CAP)
