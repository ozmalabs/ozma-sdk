# SPDX-License-Identifier: MIT
"""Small local packages, including shared sparse subtrees and retained bindings."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import PAGE, Package, Resource, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_plan_coverage import plan_coverage
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup


class Coverage(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.a, self.b = _leaf(b'a' * PAGE), _leaf(b'odd')
        self.entries = [(self.b, LeafPlan(3, groups=(XorGroup('tail', ('d0', 'd1', 'p')),))),
                        (self.a, LeafPlan(PAGE, ('copy',)))]

    def build(self, alignment=None):
        path = self.directory / f'{alignment}.ozma'
        with Package.create(path, package_id='fixture', alignment=alignment) as pack:
            with pack.workspace(expected=pack.head) as w:
                rev = w.put('table', b'a' * PAGE + b'odd', layout='paged')
                single = w.put('one', b'a' * PAGE)
                w.put('excluded', b'outside')
                empty = w.put('disk', b'')
            first = pack.head
            with pack.workspace(expected=first) as w:
                copy = w.clone('table', pack.resolve('table'), rep='archive')
                new = w.patch('table', PAGE, b'new', expected=rev)
                disk = w.truncate('disk', 1 << 40, layout='paged', expected=empty)
            second = pack.head
            with pack.workspace(expected=second) as w:
                w.retire('table')
            self.old = Pin(first, 'table', 'native', rev)
            self.single = Pin(first, 'one', 'native', single)
            self.copy = Pin(pack.head, 'table', 'archive', copy)
            self.new = Pin(second, 'table', 'native', new)
            self.disk = Pin(second, 'disk', 'native', disk)
            self.empty = Pin(first, 'disk', 'native', empty)
            self.head = pack.head
        return path

    def test_historical_mixed_layouts(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), Package.open(self.build(alignment)) as p:
                p.verify(expected=self.head)
                with self.assertRaises(KeyError):
                    p.resolve('table')
                pins = [self.old, self.single, self.copy, self.old, self.new]
                entries = self.entries + [self.entries[1], (_leaf(b'new'), LeafPlan(3, ('new',)))]
                p.db.execute('PRAGMA query_only=ON')
                before = p.db.total_changes
                sql = []
                p.db.set_trace_callback(sql.append)
                result = plan_coverage(p, 'fixture', pins, entries, scope='batch')
                p.db.set_trace_callback(None)
                self.assertTrue(sql and all(q.lstrip().startswith('SELECT ') for q in sql))
                self.assertEqual(p.db.total_changes, before)
                self.assertTrue(result.exact)
                self.assertEqual(result.pins, tuple(pins))
                self.assertEqual(result.roots[1], self.a)
                self.assertEqual(result.roots[0], result.roots[2])
                self.assertEqual(result.branches[result.roots[0]].references, (0, 2, 3))
                self.assertEqual(result.leaves[self.a].references, (0, 1, 2, 3, 4))
                self.assertEqual(result.leaves[self.b].references, (0, 2, 3))
                self.assertEqual(result.leaves[_leaf(b'new')].references, (4,))
                self.assertEqual(result.plan_entries[self.a], (1, 2))
                self.assertEqual((len(result.leaves), len(result.branches)), (3, 2))
                with self.assertRaises(TypeError):
                    result.leaves[self.a] = None

    def test_sparse_and_empty(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), Package.open(self.build(alignment)) as p:
                zero = _leaf(bytes(PAGE))
                entries = [(zero, LeafPlan(PAGE, ('zero',))), (_leaf(b''), LeafPlan(0, ('empty',)))]
                with patch.object(Resource, 'read', side_effect=AssertionError), \
                        patch.object(p, 'block', wraps=p.block) as reads:
                    result = plan_coverage(p, 'fixture', [self.disk, self.empty, self.disk], entries,
                                           scope='sparse', max_blocks=7, max_edges=272, max_memberships=13)
                    self.assertEqual(reads.call_count, 7)
                self.assertTrue(result.exact)
                self.assertEqual(len(result.branches), 5)
                self.assertEqual(result.leaves[zero].references, (0, 2))
                self.assertEqual(result.leaves[_leaf(b'')].references, (1,))
                self.assertEqual(result.branches[result.roots[0]].logical_bytes, 1 << 40)
                gap = plan_coverage(p, 'fixture', [self.disk, self.empty], entries[:1], scope='sparse')
                self.assertEqual(gap.missing, (_leaf(b''),))
                self.assertFalse(gap.exact)
                wrong = plan_coverage(p, 'fixture', [self.empty],
                                      [(_leaf(b''), LeafPlan(1, ('wrong',)))], scope='sparse')
                self.assertEqual(wrong.mismatched, {_leaf(b''): (0, 1)})
                self.assertFalse(wrong.exact)
                for limit in ({'max_blocks': 5}, {'max_edges': 271}, {'max_memberships': 5}):
                    with self.assertRaises(ValueError):
                        plan_coverage(p, 'fixture', [self.disk], entries, scope='sparse', **limit)

    def test_gaps_and_no_probe_of_extras(self):
        with Package.open(self.build()) as p:
            branch = p.resolve('table', at=self.old.generation).root
            outside = _leaf(b'outside')
            absent = _leaf(b'absent')
            entries = [(self.a, LeafPlan(PAGE-1, ('short',))), (branch, LeafPlan(1, ('branch',))),
                       (outside, LeafPlan(7, ('other',))), (absent, LeafPlan(6, ('unseen',)))]
            with patch.object(p, 'block', wraps=p.block) as reads:
                report = plan_coverage(p, 'fixture', [self.old], entries, scope='one')
                self.assertEqual({c.args[0] for c in reads.call_args_list}, {branch, self.a, self.b})
            self.assertFalse(report.exact)
            self.assertEqual(report.missing, (self.b,))
            self.assertEqual(report.extra, (branch, outside, absent))
            self.assertEqual(report.mismatched, {self.a: (PAGE, PAGE-1)})
            for declarations in ([], ()):
                report = plan_coverage(p, 'fixture', [self.old], declarations, scope='one')
                self.assertFalse(report.exact)
                self.assertEqual(set(report.missing), {self.a, self.b})
            for only in (entries[:1] + self.entries[:1], self.entries + entries[1:2], self.entries[:1]):
                self.assertFalse(plan_coverage(p, 'fixture', [self.old], only, scope='one').exact)

    def test_plan_validation_and_pin_failures(self):
        with Package.open(self.build()) as p:
            incomplete = LeafPlan(3, groups=(XorGroup('g', ('x', None, 'p')),))
            for entries in (dict(self.entries), [(self.b, incomplete)], self.entries + [(self.a, LeafPlan(2, ('x',)))],
                            self.entries + [(_leaf(b'z'), LeafPlan(1, ('copy',)))], self.entries * 4097):
                with self.assertRaises(ValueError):
                    plan_coverage(p, 'fixture', [self.old], entries, scope='one')
            with self.assertRaises(ValueError):
                plan_coverage(p, 'fixture', [self.old], [], scope='')
            for pins in ([], [replace(self.old, revision=self.new.revision)],
                         [replace(self.old, generation=self.head)]):
                with self.assertRaises((KeyError, ValueError)):
                    plan_coverage(p, 'fixture', pins, self.entries, scope='one')
            with patch.object(p, 'resolve', side_effect=AssertionError), self.assertRaises(ValueError):
                plan_coverage(p, 'other', [self.old], self.entries, scope='one')

    def test_provider_and_workspace_refused(self):
        path = self.build()
        with Package.open(path, blocks=self.fail) as p, self.assertRaises(ValueError):
            plan_coverage(p, 'fixture', [self.old], self.entries, scope='one')
        with Package.open(path, writable=True) as p:
            with self.assertRaisesRegex(ValueError, 'committed local'), p.workspace(expected=p.head):
                plan_coverage(p, 'fixture', [self.old], self.entries, scope='one')
            self.assertEqual(p.head, self.head)

    def test_aligned_provider_rejected_before_resolution(self):
        with Package.open(self.build(4096)) as p, patch.object(p.volume, 'provider', self.fail), \
                patch.object(p, 'resolve', side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, 'committed local'):
                plan_coverage(p, 'fixture', [self.old], self.entries, scope='one')


if __name__ == '__main__':
    unittest.main()
