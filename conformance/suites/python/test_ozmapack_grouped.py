# SPDX-License-Identifier: MIT
"""Opt-in 16 KiB grouped bytes within the existing v1 record types."""
from dataclasses import replace
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, FANOUT, GROUP_LEAF, PAGE, Resource, Workspace
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_layout import check_layout, checked_append
from test_ozmapack_layouts import MemoryPack, ShortReads


class Grouped(unittest.TestCase):
    def test_three_layouts_share_one_thin_tail(self):
        data = random.Random(16).randbytes(CHUNK + 3)
        layouts = ('stream', 'grouped', 'paged')
        store, calls = {}, []
        with TemporaryDirectory() as tmp:
            thin = Path(tmp) / 'thin'
            with Package.create(Path(tmp) / 'source') as p:
                with p.workspace(expected=p.head) as w:
                    for layout in layouts:
                        w.put(layout, data, layout=layout)
                point = p.head
                p.thin(thin, publish=store.__setitem__)

            def fetch(key):
                calls.append(len(store[key]))
                return store[key]

            with Package.open(thin, blocks=fetch) as p:
                p.enable_block_cache(max_bytes=3, authorize=store.__contains__, admit=lambda *_: True)
                for layout in layouts:
                    self.assertEqual(p.resolve(layout).read(CHUNK - 1, 4), data[-4:])
                self.assertEqual(calls, [CHUNK, 3, GROUP_LEAF, PAGE])
                self.assertEqual(p.block_cache_info()['hits'], 2)
                p.verify(expected=point)

    def test_append_matches_put_history_and_boundaries(self):
        end = FANOUT * CHUNK
        data = random.Random(17).randbytes(end + 33)
        options = dict(layout='grouped', rep='raw', metadata={'tag': 'history'})
        with MemoryPack() as p, MemoryPack() as reference:
            with p.workspace(expected=p.head) as w:
                rev = w.put('asset', b'', **options)
            pin = Pin(p.head, 'asset', 'raw', rev)
            self.assertEqual(check_layout(p, p.id, pin).compatible, ('stream', 'paged', 'grouped'))
            start = 0
            for n in (1, PAGE, PAGE+1, GROUP_LEAF-1, GROUP_LEAF, GROUP_LEAF+1,
                      CHUNK-1, CHUNK, CHUNK+1, end-1, end, end+1, len(data)):
                before = pin
                pin = checked_append(p, p.id, before, data[start:n], layout='grouped')
                with reference.workspace(expected=reference.head) as w:
                    self.assertEqual(pin.revision, w.put('asset', ShortReads(data[:n]), **options))
                result = check_layout(p, p.id, pin)
                self.assertEqual(result.compatible, ('grouped',))
                self.assertEqual(result.height, 2 if n <= CHUNK else 3 if n <= end else 4)
                inv = dependencies(p, (pin,))
                self.assertEqual(len(inv.blocks[result.root].children), 1)
                self.assertEqual(max(b.logical_bytes for b in inv.blocks.values() if not b.height),
                                 min(16384, n))
                self.assertEqual(p.resolve('asset', 'raw').read(0,n), data[:n])
                self.assertEqual(p.resolve('asset', 'raw', at=before.generation).read(0,n), data[:start])
                start = n
            self.assertEqual(p.verify()['changes'], 14)

    def test_grouped_relayout_patch_and_reopen(self):
        data = random.Random(52).randbytes(2*CHUNK+33)
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'package'
                with Package.create(path, alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        stream = w.put('f', data, metadata={'path': 'files/f'})
                    first = p.head
                    with patch.object(Resource, 'open', side_effect=AssertionError('early read')):
                        with self.assertRaisesRegex(ValueError, 'limit'), p.workspace(expected=first) as w:
                            w.relayout('f', layout='grouped', expected=stream, max_bytes=len(data)-1)
                    with p.workspace(expected=first) as w:
                        grouped = w.relayout('f', layout='grouped', expected=stream, max_bytes=len(data))
                    middle = p.head
                    with p.workspace(expected=p.head) as w:
                        paged = w.relayout('f', layout='paged', expected=grouped, max_bytes=len(data))
                    with p.workspace(expected=p.head) as w:
                        self.assertEqual(grouped, w.relayout('f', layout='grouped', expected=paged,
                                                           max_bytes=len(data)))
                    with p.workspace(expected=p.head) as w:
                        rev = w.patch('f', GROUP_LEAF-1, b'XY', expected=grouped)
                    after = checked_append(p, p.id, Pin(p.head,'f','native',rev), b'!', layout='grouped')
                with Package.open(path) as p:
                    self.assertEqual(check_layout(p, p.id, after).compatible, ('grouped',))
                    self.assertEqual(p.files()['files/f'].read(0,len(data)+1),
                                     data[:GROUP_LEAF-1]+b'XY'+data[GROUP_LEAF+1:]+b'!')
                    for point in (first, middle):
                        self.assertEqual(p.resolve('f', at=point).read(0,len(data)), data)
                    p.verify(expected=after.generation)

    def test_wrong_layout_and_sparse_operations_refused(self):
        for n in (1, PAGE, GROUP_LEAF, CHUNK, 2*CHUNK+33, CHUNK*FANOUT):
            with self.subTest(n=n), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('f', b'a'*n, layout='grouped')
                point = p.head
                with patch.object(Workspace, '_store', side_effect=AssertionError('premature write')):
                    for choice in ('stream','paged'):
                        with self.assertRaisesRegex(ValueError, 'layout'), p.workspace(expected=point) as w:
                            w.append('f', b'!', expected=rev, layout=choice)
                    for choice in ('grouped','paged'):
                        for op, args in [('truncate',(0,)), ('punch',(0,1)), ('sparse_write',(n,b'x'))]:
                            with self.assertRaisesRegex(ValueError, 'paged'), p.workspace(expected=point) as w:
                                getattr(w, op)('f', *args, expected=rev, layout=choice)
                self.assertEqual(p.head, point)
        for choice in ('stream','paged'):
            with MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('f', b'x', layout=choice)
                with self.assertRaisesRegex(ValueError, 'layout'), p.workspace(expected=p.head) as w:
                    w.append('f', b'!', layout='grouped', expected=rev)

    def test_mixed_interior_or_wrong_wrapper(self):
        for malformed in ('interior', 'wrapper'):
            with self.subTest(malformed=malformed), MemoryPack() as p:
                with p.workspace(expected=p.head) as w:
                    bad = w._page_group(b'x'*CHUNK)
                    tail = w._page_group(b'y'*33)
                    if malformed == 'interior':
                        root = w._store(None, [w._store(None, [bad, tail])])
                        height = 3
                    else:
                        root = w._store(None, [tail, tail])
                        height = 2
                    rev = w._revision('f', 'native', 'bytes', '{}', (*root, height))
                pin = Pin(p.head, 'f', 'native', rev)
                p.verify()
                self.assertEqual(check_layout(p, p.id, pin).compatible, ())
                with patch.object(Workspace, '_store', side_effect=AssertionError('premature write')):
                    with self.assertRaisesRegex(ValueError, 'layout'), p.workspace(expected=p.head) as w:
                        w.append('f', b'!', layout='grouped', expected=rev)
                    with self.assertRaisesRegex(ValueError, 'layout'):
                        checked_append(p, p.id, pin, b'!', layout='grouped')
                self.assertEqual(p.head, pin.generation)

    def test_limits_stale_and_rollback(self):
        with MemoryPack() as p:
            for options in ({'codec':object()}, {'reflink':True}, {'kind':'custom'}, {'kind':'org.ozma.frame/1'}):
                with self.assertRaisesRegex(ValueError, 'plain bytes'), p.workspace(expected=p.head) as w:
                    w.put('f', b'abc', layout='grouped', **options)
            with p.workspace(expected=p.head) as w:
                rev = w.put('f', b'a'*CHUNK, layout='grouped')
            pin = Pin(p.head, 'f', 'native', rev)
            before = p.verify()
            with self.assertRaisesRegex(ValueError, 'node limit'):
                checked_append(p, p.id, pin, b'x', layout='grouped', max_nodes=2)
            with self.assertRaisesRegex(ValueError, 'revision'):
                checked_append(p, p.id, replace(pin,revision='0'*64), b'x', layout='grouped')
            with self.assertRaisesRegex(RuntimeError, 'abort'), p.workspace(expected=p.head) as w:
                w.append('f', b'xyz', layout='grouped', expected=rev)
                raise RuntimeError('abort')
            self.assertEqual(p.verify(),before)
            checked_append(p, p.id, pin, b'x', layout='grouped')
            with self.assertRaisesRegex(ValueError, 'stale generation'):
                checked_append(p, p.id, pin, b'x', layout='grouped')
