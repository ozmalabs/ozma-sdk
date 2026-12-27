# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout


class MixedSparseTransaction(unittest.TestCase):
    def test_last_budget_failure_and_retry(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'mixed'
                keys = ('stream', 'grouped', 'paged')
                raw = b'x'*65537
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        rev = {k: w.put(k, raw, layout=k) for k in keys}
                    head = p.head
                    caps = {}
                    for k in keys:
                        shape = check_layout(p, p.id, Pin(head, k, 'native', rev[k]))
                        caps[k] = dict(max_nodes=shape.nodes, max_edges=shape.edges)

                # Shrinking crosses a two-slot root, then decodes the first
                # 64 KiB region's sixteen pages. The discarded tail is skipped.
                caps['paged']['max_rebuild_edges'] = 2 + 16

                def edit(w, last):
                    w.stream_sparse_write('stream', 65539, b'y', expected=rev['stream'], **caps['stream'])
                    w.grouped_punch('grouped', 16383, 2, expected=rev['grouped'], **caps['grouped'])
                    w.paged_truncate('paged', 4096, expected=rev['paged'], **last)

                for field, reason in [('max_nodes', 'layout node limit'),
                                      ('max_edges', 'layout edge limit'),
                                      ('max_rebuild_edges', 'rebuild edge limit')]:
                    short = caps['paged'].copy()
                    short[field] -= 1
                    with Package.open(path, writable=True) as p:
                        with self.assertRaisesRegex(ValueError, reason):
                            with p.workspace(expected=head) as w:
                                edit(w, short)
                    with Package.open(path) as p:
                        self.assertEqual(p.head, head)
                        self.assertEqual({k: p.resolve(k).revision for k in keys}, rev)
                        p.verify(expected=head)
                with Package.open(path, writable=True) as p:
                    with p.workspace(expected=head) as w:
                        edit(w, caps['paged'])
                    new = p.head
                with Package.open(path) as p:
                    self.assertNotEqual(new, head)
                    self.assertEqual(p.resolve('stream').read(65536, 4), b'x\0\0y')
                    self.assertEqual(p.resolve('grouped').read(16382, 4), b'x\0\0x')
                    self.assertEqual(p.resolve('paged').size, 4096)
                    for k in keys:
                        self.assertEqual(p.resolve(k, at=head).revision, rev[k])
                        self.assertEqual(p.resolve(k, at=head).read(65536, 1), b'x')
                    p.verify(expected=new)
