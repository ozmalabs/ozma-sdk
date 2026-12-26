# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, Workspace
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_operations=262144)


def put(p, data, layout='stream', kind='bytes'):
    with p.workspace(expected=p.head) as w:
        rev = w.put('item', data, layout=layout, kind=kind, rep='raw')
    return Pin(p.head, 'item', 'raw', rev)


def estimate(p, pin, layout='paged', **limits):
    return estimate_relayout(p, p.id, pin, layout=layout, **(LIMITS | limits))


def convert(p, pin, layout):
    with p.workspace(expected=pin.generation) as w:
        rev = w.relayout('item', layout=layout, rep='raw', expected=pin.revision, max_bytes=LIMITS['max_bytes'])
    return replace(pin, generation=p.head, revision=rev)


class Estimate(unittest.TestCase):
    def test_all_pairs_and_read_only_reopen(self):
        data = random.Random(42).randbytes(2*CHUNK+33)
        for alignment in (None, 4096):
            for src in ('stream', 'grouped', 'paged'):
                for dst in ('stream', 'grouped', 'paged'):
                    with self.subTest(alignment=alignment, src=src, dst=dst), TemporaryDirectory() as tmp:
                        path = Path(tmp)/'pack'
                        with Package.create(path, alignment=alignment) as p:
                            pin = put(p, data, src)
                        before = sha256(path.read_bytes()).digest()
                        with Package.open(path) as p:
                            sql = []
                            p.db.set_trace_callback(sql.append)
                            with patch.object(Workspace, '_store', side_effect=AssertionError('writer called')):
                                report = estimate(p, pin, dst)
                            self.assertTrue(sql and all(s.startswith(('SELECT ', 'PRAGMA data_version')) for s in sql))
                            self.assertFalse(p.db.in_transaction)
                            self.assertEqual(p.db.total_changes, 0)
                        self.assertEqual(sha256(path.read_bytes()).digest(), before)
                        with Package.open(path, writable=True) as p:
                            self.assertEqual(report.unchanged, src == dst)
                            if src == dst:
                                self.assertEqual(report.new_bytes, 0)
                                with self.assertRaisesRegex(ValueError, 'unchanged binding'):
                                    convert(p, pin, dst)
                                continue
                            after = convert(p, pin, dst)
                            inv = dependencies(p, [pin, after])
                            new = [b for b in inv.blocks.values() if b.references == (1,)]
                            target = [b for b in inv.blocks.values() if 1 in b.references]
                            self.assertEqual(report.root, inv.roots[1])
                            self.assertEqual(report.height, inv.blocks[report.root].height)
                            self.assertEqual(report.new_blocks, len(new))
                            self.assertEqual(report.new_bytes, sum(b.block_bytes for b in new))
                            self.assertEqual(report.output_blocks, len(target))
                            self.assertEqual(report.output_bytes, sum(b.block_bytes for b in target))
                            old = estimate(p, pin, dst)
                            self.assertEqual((old.catalog_head, old.new_bytes), (p.head, 0))
                            self.assertFalse(old.unchanged)
                            back = estimate(p, after, src)
                            self.assertEqual((back.new_blocks, back.new_bytes), (0, 0))
                            self.assertEqual(convert(p, after, src).revision, pin.revision)
                            p.verify()

    def test_repetition_and_exact_bounds(self):
        with MemoryPack() as p:
            pin = put(p, bytes(2*CHUNK))
            r = estimate(p, pin)
            self.assertEqual((r.output_blocks, r.emissions), (3, 35))
            self.assertEqual(r.operations, r.source_reads + r.emissions + r.output_blocks)
            exact = dict(max_blocks=r.output_blocks, max_bytes=r.logical_bytes, max_operations=r.operations)
            self.assertEqual(estimate(p, pin, **exact), r)
            for name, cap in LIMITS.items():
                for value in (exact[name]-1, cap+1, False, -1):
                    with self.assertRaisesRegex(ValueError, 'limit'):
                        estimate(p, pin, **{name:value})
            with patch.object(p, 'block', side_effect=AssertionError('unexpected read')):
                with self.assertRaisesRegex(ValueError, 'operation limit'):
                    estimate(p, pin, max_operations=0)
            self.assertEqual(p.head, pin.generation)

    def test_scope_and_expansion(self):
        with MemoryPack() as p:
            empty = put(p, b'')
            with self.assertRaisesRegex(ValueError, 'empty resource'):
                estimate(p, empty)
            with p.workspace(expected=p.head) as w:
                rev = w.truncate('item', 1 << 40, expected=empty.revision, layout='paged', rep='raw')
            huge = replace(empty, generation=p.head, revision=rev)
            with patch.object(p, 'block', side_effect=AssertionError('expanded sparse input')):
                with self.assertRaisesRegex(ValueError, 'logical byte limit'):
                    estimate(p, huge)
            bad = put(p, b'payload', kind='custom')
            with self.assertRaisesRegex(ValueError, 'plain bytes'):
                estimate(p, bad)
            pin = put(p, b'abc')
            with self.assertRaisesRegex(ValueError, 'wrong package'):
                estimate_relayout(p, 'other', pin, layout='paged', **LIMITS)
            with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                estimate(p, replace(pin, revision='0'*64))
            with self.assertRaisesRegex(ValueError, 'unknown generation'):
                estimate(p, replace(pin, generation='0'*64))
            with self.assertRaisesRegex(ValueError, 'unknown OzmaPack layout'):
                estimate(p, pin, 'auto')
            with patch.object(p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'committed local'):
                estimate(p, pin)
            with self.assertRaisesRegex(ValueError, 'committed local'), p.workspace(expected=p.head):
                estimate(p, pin)

    def test_changed_catalog_and_corrupt_historical_reuse(self):
        with MemoryPack() as p:
            pin = put(p, b'a'*CHUNK)
            after = convert(p, pin, 'paged')
            old_root = p.resolve('item', 'raw', at=pin.generation).root
            p.db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'bad', old_root))
            with self.assertRaisesRegex(ValueError, 'corrupt'):
                estimate(p, after, 'stream')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'compact'
            with Package.create(path) as p:
                pin = put(p, b'x')
                read = p.block
                def race(key):
                    if p.head == pin.generation:
                        with Package.open(path, writable=True) as other:
                            put(other, b'y')
                    return read(key)
                with patch.object(p, 'block', race), self.assertRaisesRegex(ValueError, 'catalog changed'):
                    estimate(p, pin)
