# SPDX-License-Identifier: MIT
"""Bounded public conversion of two readable, noncanonical v1 fixtures."""

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk.ozmapack import CHUNK, Package, Resource, _json
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout
from test_ozmapack_layouts import MemoryPack


class LayoutRecovery(unittest.TestCase):
    def test_mixed_groups(self):
        for alignment in (None, 4096):
            for wide_prefix in (True, False):
                with self.subTest(alignment=alignment, wide_prefix=wide_prefix), TemporaryDirectory() as tmp:
                    self.exercise(Path(tmp) / 'mixed.ozma', alignment, wide_prefix)

    def exercise(self, path, alignment, wide_prefix):
        raw = random.Random(16).randbytes(2 * CHUNK + 33)
        suffix = b'!' * 5000
        mixed = raw + suffix
        meta = {'path': 'data/item', 'tag': 'retained'}
        history = []
        with Package.create(path, alignment=alignment, package_id='fixture') as p:
            # Fixed v1 test vectors only. No alternate writer or layout registration.
            with p.workspace(expected=p.head) as w:
                if wide_prefix:
                    wide = [w._store(raw[i:i + 16384]) for i in range(0, 2 * CHUNK, 16384)]
                    regions = [w._store(None, wide[:4]), w._store(None, wide[4:]),
                               w._store(None, [w._store(raw[-33:])])]
                    root = w._store(None, regions)
                    first = w._revision('item', 'native', 'bytes', _json(meta), (*root, 2))
                else:
                    first = w.put('item', raw, layout='paged', metadata=meta)
            history.append((p.head, first, raw))
            with p.workspace(expected=p.head) as w:
                if wide_prefix:
                    # The 33-byte right edge fits paged append despite the wide prefix.
                    rev = w.append('item', suffix, layout='paged', expected=first)
                else:
                    # Reverse fixture: two stock regions and one 5,033-byte leaf.
                    regions = [w._page_group(raw[:CHUNK]), w._page_group(raw[CHUNK:2 * CHUNK]),
                               w._store(None, [w._store(mixed[2 * CHUNK:])])]
                    root = w._store(None, regions)
                    rev = w._revision('item', 'native', 'bytes', _json(meta), (*root, 2))
            point = p.head
            history.append((point, rev, mixed))

        with Package.open(path, writable=True) as p:
            p.verify(expected=point)
            self.assertEqual(p.resolve('item').read(0, len(mixed)), mixed)
            with self.assertRaisesRegex(ValueError, 'paged layout'), p.workspace(expected=point) as w:
                w.sparse_write('item', 0, b'XY', layout='paged', expected=rev)
            with patch.object(Resource, 'open', side_effect=AssertionError('premature read')):
                for limit, expected, reason in ((len(mixed)-1, rev, 'logical byte limit'),
                                                (len(mixed), first, 'stale revision')):
                    with self.assertRaisesRegex(ValueError, reason), p.workspace(expected=point) as w:
                        w.relayout('item', layout='paged', expected=expected, max_bytes=limit)
            self.assertEqual(p.head, point)
            self.assertEqual(p.resolve('item').revision, rev)
            with p.workspace(expected=point) as w:
                converted = w.relayout('item', layout='paged', expected=rev, max_bytes=len(mixed))
            self.assertNotEqual(converted, rev)
            history.append((p.head, converted, mixed))

        with Package.open(path, writable=True) as p:
            extra = b'+' * CHUNK
            appended = mixed + extra
            with p.workspace(expected=p.head) as w:
                rev = w.append('item', extra, layout='paged', expected=converted)
            history.append((p.head, rev, appended))
            offset = len(appended) + 4097
            with p.workspace(expected=p.head) as w:
                rev = w.sparse_write('item', offset, b'XY', layout='paged', expected=rev)
            history.append((p.head, rev, appended + bytes(4097) + b'XY'))

        with Package.open(path) as p:
            p.verify(expected=history[-1][0])
            self.assertEqual([row['revision'] for row in p.history('item')], [h[1] for h in reversed(history)])
            for i, (point, revision, data) in enumerate(history):
                r = p.resolve('item', at=point)
                self.assertEqual((r.revision, r.size, r.metadata), (revision, len(data), meta))
                self.assertEqual(r.read(0, len(data)), data)
                pin = Pin(point, 'item', 'native', revision)
                canonical = i >= 2 or (i == 0 and not wide_prefix)
                self.assertEqual(check_layout(p, 'fixture', pin).compatible,
                                 ('paged',) if canonical else ())
                if i >= 2:
                    with MemoryPack() as ref, ref.workspace(expected=ref.head) as w:
                        self.assertEqual(revision, w.put('item', data, layout='paged', metadata=meta))
