# SPDX-License-Identifier: MIT
from dataclasses import FrozenInstanceError, asdict, fields
from unittest.mock import patch
import unittest

from ozma_sdk.ozmapack import CHUNK, GROUP_LEAF, PAGE
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_sparse_estimate import SparseRebuildEstimate, estimate_sparse_rebuild
from test_ozmapack_layouts import MemoryPack


class SparseLeafEstimate(unittest.TestCase):
    layouts = (('stream', CHUNK), ('grouped', GROUP_LEAF), ('paged', PAGE))

    def edit(self, p, layout, op, args, expected):
        pin = Pin(p.head, 'x', 'native', p.resolve('x').revision)
        params = dict(size=args[0]) if op == 'truncate' else dict(
            offset=args[0], length=len(args[1]) if op == 'sparse_write' else args[1])
        plan = estimate_sparse_rebuild(p, p.id, pin, layout=layout, operation=op,
                                       max_nodes=32768, max_edges=262144, **params)
        self.assertEqual((plan.writer_leaf_reads, plan.writer_leaf_bytes), expected)
        with p.workspace(expected=p.head) as w, patch.object(p, '_block', wraps=p._block) as read:
            getattr(w, layout+'_'+op)('x', *args, expected=pin.revision, max_nodes=plan.source.nodes,
                                      max_edges=plan.source.edges, max_rebuild_edges=plan.rebuild_edges)
        leaves = [(c.args[0], c.args[1]) for c in read.call_args_list if c.args[2] == 0]
        self.assertEqual((len(leaves), sum(n for _, n in leaves)), expected)
        return leaves

    def test_whole_and_partial(self):
        for layout, unit in self.layouts:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x', bytes(2*unit), layout=layout)
                self.edit(p, layout, 'sparse_write', (0, b'x'*unit), (1, unit))
                self.edit(p, layout, 'punch', (1, 2), (1, unit))
                self.edit(p, layout, 'punch', (0, unit), (0, 0))
                self.edit(p, layout, 'sparse_write', (unit-1, b'xy'), (2, 2*unit))
                self.edit(p, layout, 'punch', (unit-1, 2), (2, 2*unit))

    def test_resize_and_gap(self):
        for layout, unit in self.layouts:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x', b'')
                self.edit(p, layout, 'truncate', (unit+13,), (0, 0))
                self.edit(p, layout, 'truncate', (2*unit,), (1, 13))
                self.edit(p, layout, 'truncate', (3*unit,), (0, 0))
                self.edit(p, layout, 'truncate', (unit+37,), (1, unit))
                self.edit(p, layout, 'truncate', (unit+12,), (1, 37))
                self.edit(p, layout, 'sparse_write', ((1 << 40)+9, b'!'), (1, 12))
                self.edit(p, layout, 'punch', (1 << 40, 100), (0, 0))
                self.edit(p, layout, 'truncate', (0,), (0, 0))

    def test_repeated_zero_digest(self):
        length = 8 << 20
        for layout, unit in self.layouts:
            with self.subTest(layout=layout), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    w.put('x', b'')
                self.edit(p, layout, 'truncate', ((1 << 63)-1,), (0, 0))
                reads = self.edit(p, layout, 'sparse_write', ((4 << 20)-1, b'W'*length),
                                  (length//unit+1, length+unit))
                self.assertEqual(len(set(reads)), 1)

    def test_detached_frozen_result(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc')
            pin = Pin(p.head, 'x', 'native', rev)
            plan = estimate_sparse_rebuild(p, p.id, pin, layout='stream', operation='truncate',
                                           size=5, max_nodes=1, max_edges=0)
        # Original positional constructor and serialized shape, after closing the package.
        copy = SparseRebuildEstimate(plan.source, 'stream', 'truncate', None, None, 5, 1, 0, 0, 0, 0)
        self.assertEqual(plan, copy)
        names = ('source', 'layout', 'operation', 'offset', 'length', 'result_size', 'revalidation_nodes',
                 'revalidation_branches', 'revalidation_edges', 'rebuild_branches', 'rebuild_edges', 'authority')
        self.assertEqual(tuple(f.name for f in fields(plan)), names)
        self.assertEqual((plan.writer_leaf_reads, plan.writer_leaf_bytes), (1, 3))
        self.assertEqual(tuple(asdict(plan)), names)
        self.assertEqual(tuple(vars(plan)), tuple(vars(copy)))
        self.assertEqual(plan.authority, 'none')
        with self.assertRaises(FrozenInstanceError):
            plan.writer_leaf_bytes = 0
