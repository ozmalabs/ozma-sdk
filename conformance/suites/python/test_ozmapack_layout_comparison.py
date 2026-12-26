# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_layout_comparison as comparison
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=128*1024**2, max_blocks=32768, max_operations=262144)
ORDER = ('paged', 'stream', 'grouped')


def put(p, data=b'x'*65536+b'tail'):
    with p.workspace(expected=p.head) as w:
        rev = w.put('file', data, rep='raw')
    return Pin(p.head, 'file', 'raw', rev)


def compare(p, pin, **changes):
    opts = dict(expected_head=p.head, layouts=ORDER, **LIMITS)
    return comparison.compare_layouts(p, p.id, pin, **(opts | changes))


class LayoutComparisonTests(unittest.TestCase):
    def test_aggregate_limits_and_order(self):
        with MemoryPack() as p:
            pin = put(p)
            estimates = [estimate_relayout(p, p.id, pin, layout=x, **LIMITS) for x in ORDER]
            exact = dict(max_bytes=sum(x.logical_bytes for x in estimates),
                         max_blocks=sum(x.output_blocks for x in estimates),
                         max_operations=sum(x.operations for x in estimates))
            report = compare(p, pin, **exact)
            self.assertEqual([o.estimate for o in report.options], estimates)
            self.assertEqual((report.total_input_bytes, report.total_output_blocks, report.total_operations),
                             tuple(exact.values()))
            self.assertEqual([x.unchanged for x in estimates], [False, True, False])
            self.assertEqual((report.source_root, report.source_height), (estimates[1].root, estimates[1].height))
            for name, limit in exact.items():
                with self.assertRaisesRegex(ValueError, 'limit'):
                    compare(p, pin, **(exact | {name: limit-1}))
            single = compare(p, pin, layouts=['grouped'])
            self.assertEqual(single.options, report.options[-1:])
            self.assertEqual(compare(p, pin, layouts=ORDER[::-1]).options, report.options[::-1])

    def test_historical_alias_zero_cost_and_read_only(self):
        data = b'a'*65536+b'xyz'
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'catalog'
                with Package.create(path, alignment=alignment) as p:
                    source = put(p, data)
                    initial = compare(p, source)
                    self.assertGreater(initial.options[0].estimate.new_bytes, 0)
                    with p.workspace(expected=p.head) as w:
                        w.put('alias', data, layout='paged')
                    with p.workspace(expected=p.head) as w:
                        w.retire('alias')
                    head = p.head
                digest = sha256(path.read_bytes()).digest()
                with Package.open(path) as p:
                    with self.assertRaisesRegex(ValueError, 'stale catalog head'):
                        compare(p, source, expected_head=source.generation)
                    sql = []
                    p.db.set_trace_callback(sql.append)
                    report = compare(p, source)
                    self.assertTrue(sql and all(s.startswith(('SELECT ', 'PRAGMA data_version')) for s in sql))
                    self.assertFalse(p.db.in_transaction or p.db.total_changes)
                    self.assertEqual(report.catalog_head, head)
                    paged, stream, grouped = report.options
                    self.assertFalse(paged.estimate.unchanged)
                    self.assertTrue(stream.estimate.unchanged)
                    self.assertGreater(grouped.estimate.new_bytes, 0)
                    for row in (paged, stream):
                        self.assertEqual((row.estimate.new_bytes, row.estimate.new_blocks), (0, 0))
                        self.assertEqual((row.reused_bytes, row.reused_blocks),
                                         (row.estimate.output_bytes, row.estimate.output_blocks))
                self.assertEqual(sha256(path.read_bytes()).digest(), digest)
                with Package.open(path, writable=True) as p:
                    before = p.verify()['blocks']
                    with self.assertRaisesRegex(ValueError, 'unchanged binding'), p.workspace(expected=head) as w:
                        w.relayout('file', layout='stream', rep='raw', expected=source.revision, max_bytes=len(data))
                    with p.workspace(expected=head) as w:
                        w.relayout('file', layout='paged', rep='raw', expected=source.revision, max_bytes=len(data))
                    self.assertEqual(p.resolve('file', 'raw').root, paged.estimate.root)
                    self.assertEqual(p.verify()['blocks'], before)
                    self.assertEqual(compare(p, source).source_root, report.source_root)

    def test_preflight_and_incomplete_evaluation(self):
        with MemoryPack() as p:
            pin = put(p)
            with patch.object(p, 'block', side_effect=AssertionError('premature block read')):
                for choices in ((), 'stream', ['stream', 'stream'], ('auto',), [None], set(ORDER)):
                    with self.assertRaises(ValueError):
                        compare(p, pin, layouts=choices)
                for name, cap in LIMITS.items():
                    opts = LIMITS.copy()
                    del opts[name]
                    with self.assertRaises(TypeError):
                        comparison.compare_layouts(p, p.id, pin, expected_head=p.head, layouts=ORDER, **opts)
                    for bad in (-1, False, cap+1):
                        with self.assertRaises(ValueError):
                            compare(p, pin, **{name: bad})
                with self.assertRaisesRegex(ValueError, 'byte limit'):
                    compare(p, pin, max_bytes=3*65540-1)
                with self.assertRaisesRegex(ValueError, 'wrong package'):
                    comparison.compare_layouts(p, 'other', pin, expected_head=p.head, layouts=ORDER, **LIMITS)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    compare(p, replace(pin, revision='0'*64))
                with patch.object(p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'committed local'):
                    compare(p, pin)
                with self.assertRaisesRegex(ValueError, 'committed local'), p.workspace(expected=p.head):
                    compare(p, pin)
            first = estimate_relayout(p, p.id, pin, layout='paged', **LIMITS)
            with patch.object(comparison, 'estimate_relayout', side_effect=[first, OSError('failed')]) as calls:
                with self.assertRaisesRegex(OSError, 'failed'):
                    compare(p, pin)
                self.assertEqual(calls.call_count, 2)
            self.assertEqual(p.head, pin.generation)

    def test_between_estimates_and_after_last(self):
        for mode in ('compact', 'aligned', 'same-head'):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                path = Path(tmp)/'catalog'
                with Package.create(path, alignment=4096 if mode=='aligned' else None) as p:
                    pin = put(p)
                    def race(*args, **kwargs):
                        result = estimate_relayout(*args, **kwargs)
                        if kwargs['layout'] == ('grouped' if mode=='same-head' else 'paged'):
                            if mode == 'same-head':
                                db = sqlite3.connect(path, isolation_level=None)
                                try:
                                    db.execute('UPDATE package SET id=?', ('changed',))
                                    db.execute('UPDATE package SET id=?', (p.id,))
                                finally:
                                    db.close()
                            else:
                                with Package.open(path, writable=True) as other:
                                    put(other, b'changed')
                        return result
                    with patch.object(comparison, 'estimate_relayout', race):
                        with self.assertRaisesRegex(ValueError, 'stale|catalog changed'):
                            compare(p, pin)
