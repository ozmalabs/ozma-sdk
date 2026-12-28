# SPDX-License-Identifier: MIT
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk import ozmapack_disk as disk
from ozma_sdk.ozmapack import CHUNK


class SnapshotFileLimit(unittest.TestCase):
    def test_unsupported_and_legacy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst = root/'copy'
            with Package.create(root/'compact') as p:
                with self.assertRaisesRegex(ValueError, 'requires aligned'):
                    p.snapshot(dst, max_file_bytes=1 << 20)
                for cap in (False, -1, 1.5, '0', 2**63):
                    with self.assertRaisesRegex(ValueError, 'invalid file byte limit'):
                        p.snapshot(dst, alignment=4096, max_file_bytes=cap)
                self.assertFalse(dst.exists())
                p.snapshot(dst, max_file_bytes=None)
                with Package.open(dst) as q:
                    self.assertIsNone(q.volume)
                    q.verify(expected=p.head)
            with Package.create(root/'aligned', alignment=4096) as p:
                with self.assertRaisesRegex(ValueError, 'does not support reflink'):
                    p.snapshot(root/'physical', reflink=True, max_file_bytes=1 << 20)
                self.assertFalse((root/'physical').exists())

    def test_active_workspace_snapshot_rejected_then_succeeds(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dst = root / 'snapshot'
            content = b'hello'
            with Package.create(root / 'aligned', alignment=4096) as p:
                initial = p.head
                with p.workspace(expected=initial) as w:
                    w.put('x', content)
                    with self.assertRaisesRegex(ValueError, 'active transaction'):
                        p.snapshot(dst, reflink=False, max_file_bytes=1 << 20)
                    self.assertFalse(dst.exists())
                head = p.head
                self.assertNotEqual(head, initial)
                self.assertEqual(p.resolve('x').read(0, len(content)), content)
                p.snapshot(dst, reflink=False, max_file_bytes=1 << 20)
                self.assertLessEqual(dst.stat().st_size, 1 << 20)
                with Package.open(dst) as q:
                    q.verify(expected=head)
                    self.assertEqual(q.resolve('x').read(0, len(content)), content)

    def test_staged_boundaries(self):
        for alignment in (4096, 65536):
            for source in (None, alignment, 65536 if alignment == 4096 else 4096):
                with self.subTest(source=source, destination=alignment), TemporaryDirectory() as tmp:
                    self.check_export(Path(tmp), source, alignment)

    def check_export(self, root, source, alignment):
        old = b'A'*CHUNK + b'end'
        with Package.create(root/'source', alignment=source) as p:
            with p.workspace(expected=p.head) as w:
                w.put('x', old)
            first = p.head
            with p.workspace(expected=first) as w:
                w.put('x', b'B'*CHUNK + b'end')
            head = p.head
            opts = {} if source == alignment else {'alignment': alignment}
            p.snapshot(root/'reference', **opts)
            end = (root/'reference').stat().st_size
            with Package.open(root/'reference') as q:
                spans = sorted(q.volume.span(d) for d, in q.db.execute('SELECT data FROM blocks'))
                catalog = q.volume.start
            reserve = 2*disk.SLOT
            payloads = [start+n for start, n in spans]
            self.assertLessEqual(payloads[-1], catalog)
            self.assertLess(catalog, end)
            dest = root/'out'
            dest.mkdir()
            dst = dest/'snapshot'
            # Observe the staged volume before it disappears on failure, including
            # initial truncate, positional block/header writes and catalog copies.
            for cap in [0, reserve-1, reserve, *(n-1 for n in payloads), catalog, end-1, end]:
                with self.subTest(cap=cap):
                    lengths = []
                    real_pwrite = os.pwrite

                    def record(fd):
                        lengths.append(os.fstat(fd).st_size)
                        self.assertLessEqual(lengths[-1], cap)

                    def observe_open(path, mode, **kwargs):
                        f = open(path, mode, **kwargs)
                        if mode == 'r+b':
                            record(f.fileno())
                            for name in ('truncate', 'write'):
                                def observed(*args, method=getattr(f, name)):
                                    result = method(*args)
                                    record(f.fileno())
                                    return result
                                setattr(f, name, observed)
                        return f

                    def observe_pwrite(fd, data, offset):
                        result = real_pwrite(fd, data, offset)
                        record(fd)
                        return result

                    with patch.object(disk, 'open', observe_open, create=True), patch.object(os, 'pwrite', observe_pwrite):
                        if cap < end:
                            with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                                p.snapshot(dst, max_file_bytes=cap, **opts)
                            self.assertEqual(list(dest.iterdir()), [])
                        else:
                            p.snapshot(dst, max_file_bytes=cap, **opts)
                    self.assertEqual(max(lengths), max(n for n in [0, reserve, *payloads, end] if n <= cap))
                    self.assertFalse(p.db.in_transaction)
                    p.verify(expected=head)
            self.assertEqual(dst.stat().st_size, end)
            with Package.open(dst) as q:
                q.verify(expected=head)
                self.assertEqual(q.volume.alignment, alignment)
                self.assertEqual(q.resolve('x', at=first).read(0, len(old)), old)
                self.assertEqual(q.resolve('x').read(0, len(old)), b'B'*CHUNK + b'end')
            saved = dst.read_bytes()
            with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                p.snapshot(dst, max_file_bytes=end-1, **opts)
            self.assertEqual(dst.read_bytes(), saved)
