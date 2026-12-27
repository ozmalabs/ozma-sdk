# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, GROUP_LEAF
from ozma_sdk.ozmapack_append_estimate import estimate_append
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import checked_append
from test_ozmapack_layouts import MemoryPack


class BoundedAppend(unittest.TestCase):
    layouts = ('stream', 'paged', 'grouped')

    def test_mixed_rollback_and_exact_retry(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        revs = {k: w.put('x', bytes(2*CHUNK+37), rep=k, layout=k) for k in self.layouts}
                    head = p.head
                    plans = {k: estimate_append(p, p.id, Pin(head, 'x', k, revs[k]), layout=k,
                                                length=1, max_edges=32) for k in self.layouts}
                    self.assertEqual([plans[k].writer_edges for k in self.layouts], [3, 4, 14])
                    self.assertEqual(plans['grouped'].writer_inspection_slots, 9)
                    self.assertEqual(plans['grouped'].writer_tail_slots, (1, 3, 1))

                def edit(w, k, **overrides):
                    plan = plans[k]
                    limits = dict(max_edges=plan.writer_edges, max_leaf_bytes=plan.writer_leaf_bytes)
                    return w.bounded_append('x', b'!', layout=k, rep=k, expected=revs[k], **(limits | overrides))

                for reason, short in [('layout edge limit', dict(max_edges=8)),
                                      ('append edge limit', dict(max_edges=13)),
                                      ('append leaf byte limit', dict(max_leaf_bytes=36))]:
                    with Package.open(path, writable=True) as p:
                        with self.assertRaisesRegex(ValueError, reason), p.workspace(expected=head) as w:
                            edit(w, 'stream')
                            edit(w, 'paged')
                            with patch.object(w, '_store', side_effect=AssertionError('premature store')):
                                edit(w, 'grouped', **short)
                    with Package.open(path) as p:
                        self.assertEqual(p.head, head)
                        self.assertEqual({k: p.resolve('x', k).revision for k in self.layouts}, revs)
                        p.verify(expected=head)
                with Package.open(path, writable=True) as p:
                    with p.workspace(expected=head) as w:
                        new = {k: edit(w, k) for k in self.layouts}
                    point = p.head
                with Package.open(path) as p:
                    for k in self.layouts:
                        self.assertEqual(p.resolve('x', k).revision, new[k])
                        self.assertEqual(p.resolve('x', k).read(2*CHUNK+36, 2), b'\0!')
                        self.assertEqual(p.resolve('x', k, at=head).read(2*CHUNK+36, 2), b'\0')
                    p.verify(expected=point)

    def test_leaf_charge_before_read_and_duplicate(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'abc')
            with p.workspace(expected=p.head) as w:
                opts = dict(layout='stream', expected=rev, max_edges=0)
                with patch.object(p, '_block', side_effect=AssertionError('leaf read')):
                    with self.assertRaisesRegex(ValueError, 'append leaf byte limit'):
                        w.bounded_append('x', b'd', max_leaf_bytes=2, **opts)
                w.bounded_append('x', b'd', max_leaf_bytes=3, **opts)
                with patch.object(w, '_store', side_effect=AssertionError('duplicate store')):
                    with self.assertRaisesRegex(ValueError, 'duplicate binding'):
                        w.bounded_append('x', b'e', max_leaf_bytes=3, **opts)
            self.assertEqual(p.resolve('x').read(0, 5), b'abcd')

    def test_exact_capacity_and_comparisons(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                revs = {k: w.put(k, bytes(CHUNK), layout=k) for k in self.layouts}
            with p.workspace(expected=p.head) as w:
                for k in self.layouts:
                    # Grouped: one wrapper + four repeated slots, then wrapper again.
                    w.bounded_append(k, bytes(CHUNK), layout=k, expected=revs[k],
                                     max_edges=6 if k == 'grouped' else 0, max_leaf_bytes=0)
            p.verify(expected=p.head)

    def test_refusals(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('x', b'x')
            opts = dict(expected=rev, layout='stream', max_edges=0, max_leaf_bytes=1)
            for change, reason in [(dict(max_edges=True), 'invalid append limit'),
                                   (dict(max_leaf_bytes=-1), 'invalid append limit'),
                                   (dict(max_edges=None), 'invalid append limit'),
                                   (dict(expected='stale'), 'stale revision'),
                                   (dict(layout='paged'), 'tree does not match append layout')]:
                with self.assertRaisesRegex(ValueError, reason), p.workspace(expected=p.head) as w:
                    w.bounded_append('x', b'y', **(opts | change))
            p.blocks = lambda key: self.fail('provider called')
            with self.assertRaisesRegex(ValueError, 'local blocks'), p.workspace(expected=p.head) as w:
                w.bounded_append('x', b'y', **opts)

    def test_grouped_tail_beyond_inspection_cap(self):
        with MemoryPack() as p:
            with p.workspace(expected=p.head) as w:
                regions = [w._page_group(bytes([i])*CHUNK, GROUP_LEAF) for i in (0, 1)]
                parents = [w._store(None, [regions[(i >> j) & 1] for j in range(64)]) for i in range(1007)]
                parents.append(w._store(None, [regions[0]]*49 + [w._page_group(b'x', GROUP_LEAF)]))
                top = w._store(None, [w._store(None, parents[i:i+64]) for i in range(0, len(parents), 64)])
                root = w._store(None, [top])
                rev = w._revision('x', 'native', 'bytes', '{}', (*root, 5))
            pin = Pin(p.head, 'x', 'native', rev)
            plan = estimate_append(p, p.id, pin, layout='grouped', length=1, max_edges=65536)
            self.assertEqual(plan.writer_inspection_slots, 65532)
            self.assertGreater(plan.writer_edges, 65536)
            with p.workspace(expected=p.head) as w:
                with self.assertRaisesRegex(ValueError, 'append edge limit'):
                    w.bounded_append('x', b'!', layout='grouped', expected=rev, max_edges=65536, max_leaf_bytes=1)
                w.bounded_append('x', b'!', layout='grouped', expected=rev,
                                 max_edges=plan.writer_edges, max_leaf_bytes=1)
            self.assertEqual(p.resolve('x').read(plan.logical_bytes-1, 2), b'x!')

    def test_checked_and_ordinary_equivalence(self):
        for layout in self.layouts:
            heads = []
            for mode in ('checked', 'ordinary', 'bounded'):
                with MemoryPack() as p:
                    with p.workspace(expected=p.head) as w:
                        rev = w.put('x', bytes(2*CHUNK+37), layout=layout)
                    pin = Pin(p.head, 'x', 'native', rev)
                    if mode == 'checked':
                        checked_append(p, p.id, pin, b'!', layout=layout)
                    else:
                        with p.workspace(expected=p.head) as w:
                            if mode == 'ordinary':
                                w.append('x', b'!', expected=rev, layout=layout)
                            else:
                                w.bounded_append('x', b'!', expected=rev, layout=layout,
                                                 max_edges=14, max_leaf_bytes=37)
                    heads.append(p.head)
            self.assertEqual(len(set(heads)), 1)
