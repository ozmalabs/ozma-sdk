# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK
from ozma_sdk.ozmapack_append_estimate import estimate_append
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_sparse_estimate import estimate_sparse_rebuild


class MixedRuntime(unittest.TestCase):
    def test_last_refusal_and_retry(self):
        data = b'x'*(CHUNK+3)
        # Each operation names a distinct representation of the same resource.
        edits = [('stream', 'sparse_write', (CHUNK-1, b'YZ'), dict(offset=CHUNK-1, length=2)),
                 ('grouped', 'truncate', (CHUNK,), dict(size=CHUNK)),
                 ('paged', 'punch', (1, 2), dict(offset=1, length=2)),
                 ('grouped', 'append', (b'!',), dict(length=1))]
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        revs = {op: w.put('x', data, layout=k, rep=op) for k, op, _, _ in edits}
                    head = p.head
                    limits = {}
                    for k, op, _, params in edits:
                        pin = Pin(head, 'x', op, revs[op])
                        if op == 'append':
                            a = estimate_append(p, p.id, pin, layout=k, max_edges=64, **params)
                            limits[op] = dict(max_edges=a.writer_edges, max_leaf_bytes=a.writer_leaf_bytes)
                        else:
                            s = estimate_sparse_rebuild(p, p.id, pin, layout=k, operation=op,
                                                       max_nodes=64, max_edges=64, **params)
                            limits[op] = dict(max_nodes=s.revalidation_nodes, max_edges=s.revalidation_edges,
                                              max_rebuild_edges=s.rebuild_edges, max_leaf_bytes=s.writer_leaf_bytes)

                def batch(order, short=None):
                    with Package.open(path, writable=True) as p, p.workspace(expected=head) as w:
                        for k, op, args, _ in order:
                            caps = limits[op].copy()
                            if short and op == order[-1][1]:
                                caps[short] -= 1
                            if op == 'append':
                                w.bounded_append('x', *args, layout=k, rep=op, expected=revs[op], **caps)
                            else:
                                getattr(w, k+'_'+op)('x', *args, rep=op, expected=revs[op], **caps)

                for order, field, reason in [(edits, 'max_leaf_bytes', 'append leaf byte limit'),
                                             (edits, 'max_edges', 'append edge limit'),
                                             (edits[1:]+edits[:1], 'max_leaf_bytes', 'sparse leaf byte limit'),
                                             (edits[1:]+edits[:1], 'max_rebuild_edges', 'rebuild edge limit')]:
                    with self.assertRaisesRegex(ValueError, reason):
                        batch(order, field)
                    with Package.open(path) as p:
                        self.assertEqual(p.head, head)
                        self.assertEqual({op: p.resolve('x', op).revision for op in revs}, revs)
                        p.verify(expected=head)
                batch(edits)
                with Package.open(path) as p:
                    self.assertEqual(p.verify(expected=p.head)['changes'], 8)
                    self.assertEqual(p.resolve('x', 'append').read(len(data), 1), b'!')
                    self.assertEqual(p.resolve('x', 'punch').read(0, 4), b'x\0\0x')
                    self.assertEqual(p.resolve('x', 'truncate').size, CHUNK)
                    self.assertEqual(p.resolve('x', 'sparse_write').read(CHUNK-1, 2), b'YZ')
                    for op in revs:
                        self.assertEqual(p.resolve('x', op, at=head).revision, revs[op])
