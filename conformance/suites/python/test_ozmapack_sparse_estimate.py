# SPDX-License-Identifier: MIT
from dataclasses import FrozenInstanceError, replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, FANOUT, Workspace
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_sparse_estimate import estimate_sparse_rebuild
from test_ozmapack_layouts import MemoryPack


class SparseEstimate(unittest.TestCase):
    limits = dict(max_nodes=32768, max_edges=262144)
    layouts = ('stream', 'grouped', 'paged')

    def estimate(self, p, pin, layout, op, *args):
        params = dict(size=args[0]) if op == 'truncate' else dict(
            offset=args[0], length=len(args[1]) if op == 'sparse_write' else args[1])
        before = (p.head, p.db.total_changes)
        with patch.object(Workspace, '_store', side_effect=AssertionError('store')), \
             patch.object(p, 'workspace', side_effect=AssertionError('workspace')):
            result = estimate_sparse_rebuild(p, p.id, pin, layout=layout, operation=op, **params, **self.limits)
        self.assertEqual(before, (p.head, p.db.total_changes))
        self.assertEqual(result.source.pin, pin)
        self.assertEqual(result.source.package_id, p.id)
        self.assertEqual(result.authority, 'none')
        self.assertEqual((result.revalidation_nodes, result.revalidation_branches, result.revalidation_edges),
                         (result.source.nodes, result.source.branches, result.source.edges))
        return result

    def apply(self, p, pin, layout, op, *args):
        plan = self.estimate(p, pin, layout, op, *args)
        opts = dict(rep='alt', expected=pin.revision, max_nodes=plan.source.nodes, max_edges=plan.source.edges)
        if plan.rebuild_edges:
            with self.assertRaisesRegex(ValueError, 'rebuild edge limit'), p.workspace(expected=pin.generation) as w:
                getattr(w, layout+'_'+op)('x', *args, max_rebuild_edges=plan.rebuild_edges-1, **opts)
            self.assertEqual(p.head, pin.generation)
        with p.workspace(expected=pin.generation) as w:
            rev = getattr(w, layout+'_'+op)('x', *args, max_rebuild_edges=plan.rebuild_edges, **opts)
        self.assertEqual(p.resolve('x', 'alt').size, plan.result_size)
        self.assertEqual(self.estimate(p, pin, layout, op, *args), plan)
        return Pin(p.head, 'x', 'alt', rev), plan

    def test_height_changes_and_grouped_wrapper(self):
        edge = CHUNK*FANOUT
        for layout in self.layouts:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'', rep='alt')
                pin = Pin(p.head, 'x', 'alt', rev)
                for size in (1, CHUNK-1, CHUNK, CHUNK+1, edge-1, edge, edge+1, edge, CHUNK, 1, 0):
                    pin, plan = self.apply(p, pin, layout, 'truncate', size)
                    if not plan.source.logical_bytes:
                        self.assertEqual(plan.rebuild_edges, 0)
                self.assertEqual(plan.rebuild_edges, int(layout == 'grouped'))
                p.verify(expected=p.head)

    def test_repeated_children_and_clipped_punch(self):
        end = (1 << 63)-1
        for layout, branches, edges in [('stream', 10, 608), ('grouped', 140, 1125), ('paged', 139, 2672)]:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'', rep='alt')
                pin, _ = self.apply(p, Pin(p.head, 'x', 'alt', rev), layout, 'truncate', end)
                start = CHUNK*FANOUT-1
                pin, plan = self.apply(p, pin, layout, 'sparse_write', start, b'W'*(8 << 20))
                self.assertEqual((plan.rebuild_branches, plan.rebuild_edges), (branches, edges))
                self.assertEqual(p.resolve('x', 'alt').read(start-1, 3), b'\0WW')
                pin, _ = self.apply(p, pin, layout, 'punch', start+1, end)
                self.assertEqual(p.resolve('x', 'alt').read(start, 2), b'W\0')
                p.verify(expected=p.head)

    def test_nonstandard_and_wrong_layout(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                root = w._store(None, [w._store(b'a'), w._store(bytes(CHUNK))])
                odd = w._revision('odd', 'native', 'bytes', '{}', (*root, 1))
                normal = w.put('x', b'abc')
            p.verify(expected=p.head)
            for layout in self.layouts:
                with self.assertRaisesRegex(ValueError, 'incompatible source'):
                    self.estimate(p, Pin(p.head, 'odd', 'native', odd), layout, 'truncate', 0)
            with self.assertRaisesRegex(ValueError, 'incompatible source'):
                self.estimate(p, Pin(p.head, 'x', 'native', normal), 'paged', 'truncate', 0)

    def test_frozen_result_limits_and_noop(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc', layout='paged', rep='alt')
            pin = Pin(p.head, 'x', 'alt', rev)
            opts = dict(layout='paged', operation='sparse_write', offset=0, length=3, max_nodes=2, max_edges=1)
            original = opts.copy()
            p.db.execute('PRAGMA query_only=ON')
            plan = estimate_sparse_rebuild(p, p.id, pin, **opts)
            self.assertEqual(opts, original)
            with self.assertRaises(FrozenInstanceError):
                plan.authority = 'write'
            for changes in (dict(max_nodes=1), dict(max_edges=0), dict(length=0), dict(length=True),
                            dict(length=(8 << 20)+1), dict(offset=-1), dict(offset=1 << 63),
                            dict(size=2), dict(operation='append'), dict(layout='unknown')):
                with self.assertRaises(ValueError):
                    estimate_sparse_rebuild(p, p.id, pin, **(opts | changes))
            with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                estimate_sparse_rebuild(p, p.id, replace(pin, revision='0'*64), **opts)
            p.db.execute('PRAGMA query_only=OFF')
            with self.assertRaisesRegex(ValueError, 'unchanged binding'), p.workspace(expected=p.head) as w:
                w.paged_sparse_write('x', 0, b'abc', rep='alt', expected=rev,
                                     max_rebuild_edges=plan.rebuild_edges, **self.limits)
