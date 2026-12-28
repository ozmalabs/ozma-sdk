# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack import _leaf
from ozma_sdk.ozmapack_aligned_output import (
    AlignedHistory, JointRequest, compare_aligned_outputs)
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_disk import ALIGNMENTS, SLOT
from ozma_sdk.ozmapack_file_growth import CatalogPoint
from ozma_sdk.ozmapack_output_comparison import Edit, Emission, Limits, Receipt, Request
from ozma_sdk.ozmapack_output_trace import TraceRequest, publish_traced_edit


def tag(i):
    return f'{i:064x}'


class AlignedOutputs(unittest.TestCase):
    def setUp(self):
        self.a = a = 4096
        self.base = b = 2*SLOT
        self.q = JointRequest(Request(tag(0), (tag(1), tag(2)), ('stream', 'paged'),
                                      Limits(1, 3, 1, 3)), b+4*a)
        hit = Emission(tag(3), False, 3)
        edits = tuple(Edit(tag(i), tag(9+i), tag(10+i),
                           (hit, Emission(tag(20+i), True, 3))) for i in (1, 2))
        self.points = tuple(CatalogPoint(7+i, tag(10+i), b+2*i*a, a, bytes([i])*32)
                            for i in range(3))
        self.batch = tuple(AlignedHistory(Receipt(tag(0), layout, tag(40+i), edits),
                                          a, b+a, self.points)
                           for i, layout in enumerate(self.q.output.layouts))
        self.h = self.batch[0]
        self.calls = []

    def check(self, *, cap=None, limits=None, first=None, batch=None):
        q = self.q
        if cap is not None:
            q = replace(q, max_file_bytes=cap)
        if limits is not None:
            q = replace(q, output=replace(q.output, limits=limits))
        if batch is None:
            batch = (first or self.h, self.batch[1])

        def confirm(stage, request, histories):
            self.assertIs(request, q)
            self.assertIs(histories, batch)
            self.calls.append(stage)
            return True

        return compare_aligned_outputs(q, batch, confirm=confirm)

    def test_prefix_reset_catalog_and_exact_end(self):
        report = self.check()
        self.assertEqual((report.outcome, report.authority), ('infeasible', 'none'))
        self.assertEqual(report.completing_layouts, ())
        self.assertEqual(self.calls, ['start', 'release'])
        for row in report.rows:
            self.assertEqual((row.completed, row.stage, row.first_refusal, row.emission),
                             (1, 'catalog', 2, None))
            self.assertEqual((row.charged, row.suffix), (self.q.output.limits, 3))
        end = self.base+5*self.a
        self.assertEqual(self.check(cap=end-1).rows[0].stage, 'catalog')
        report = self.check(cap=end)
        self.assertEqual(report.completing_layouts, ('stream', 'paged'))
        row = report.rows[0]
        self.assertEqual((row.completed, row.first_refusal, row.stage, row.limit,
                          row.published_end, row.suffix), (2, None, 'complete', None, end, 0))

    def test_admission_precedes_truncation_and_output(self):
        end = self.base+5*self.a
        report = self.check(cap=end, first=replace(self.h, file_length=end+1))
        self.assertEqual(report.outcome, 'complete')
        self.assertEqual(report.completing_layouts, ('paged',))
        row, other = report.rows
        self.assertEqual((row.stage, row.emission, row.completed, row.suffix, row.charged),
                         ('admission', None, 0, 4*self.a+1, Limits(0, 0, 0, 0)))
        self.assertEqual(other.completed, 2)
        row = self.check(cap=end, first=replace(self.h, file_length=end),
                         limits=Limits(0, 0, 0, 0)).rows[0]
        self.assertEqual((row.stage, row.limit, row.suffix), ('output', 'max_comparisons', 0))

    def test_minimum_file_bytes_and_peak_edit_full_reference(self):
        end = self.base + 5 * self.a
        for initial, peak, index, short in ((self.h.file_length, end, 2, 'catalog'),
                                            (end, end, 0, 'admission'),
                                            (end + 1, end + 1, 0, 'admission')):
            history = replace(self.h, file_length=initial)
            for cap, limits, stage in ((peak, None, 'complete'), (peak - 1, None, short),
                                       (peak, Limits(0, 0, 0, 0), 'output')):
                with self.subTest(initial=initial, stage=stage):
                    row = self.check(first=history, cap=cap, limits=limits).rows[0]
                    self.assertEqual((row.stage, row.minimum_file_bytes, row.peak_edit),
                                     (stage, peak, index))
                    self.assertEqual(history, replace(self.h, file_length=initial))
        row = self.check(cap=self.h.file_length + 2).rows[0]
        self.assertEqual((row.stage, row.minimum_file_bytes, row.peak_edit),
                         ('extension', end, 2))

    def test_charge_before_extension_and_output_precedence(self):
        cap = self.h.file_length+2
        row = self.check(cap=cap).rows[0]
        self.assertEqual((row.stage, row.limit, row.emission, row.charged, row.suffix),
                         ('extension', 'max_file_bytes', 2, Limits(1, 3, 1, 3), 0))
        self.assertEqual(self.check(cap=cap+1).rows[0].stage, 'catalog')
        for n, size, axis in [(0, 0, 'max_new_blocks'), (1, 2, 'max_new_bytes')]:
            row = self.check(cap=cap, limits=Limits(1, 3, n, size)).rows[0]
            self.assertEqual((row.stage, row.limit, row.emission, row.charged),
                             ('output', axis, 2, Limits(1, 3, 0, 0)))

    def test_empty_miss_hit_and_no_emissions(self):
        empty = Emission(_leaf(b''), True, 0)
        a, b = self.h.output.edits
        edits = (replace(a, outputs=(empty, replace(empty, new=False))), replace(b, outputs=()))
        points = tuple(replace(p, start=self.base+i*self.a, length=1) for i, p in enumerate(self.points))
        h = replace(self.h, output=replace(self.h.output, edits=edits), catalogs=points,
                    file_length=self.base+1)
        row = self.check(first=h, cap=h.file_length, limits=Limits(1, 0, 1, 0)).rows[0]
        self.assertEqual((row.stage, row.charged, row.suffix), ('catalog', Limits(1, 0, 1, 0), 0))
        row = self.check(first=h, limits=Limits(0, 0, 1, 0)).rows[0]
        self.assertEqual((row.stage, row.emission), ('output', 2))
        self.assertEqual(self.check(first=h).rows[0].charged, Limits(0, 0, 0, 0))

    def test_missing_never_confirms(self):
        h = self.h
        for first in (None, replace(h, output=None), replace(h, alignment=None),
                      replace(h, file_length=None), replace(h, catalogs=None),
                      replace(h, catalogs=self.points[:-1]), replace(h, catalogs=(None, *self.points[1:])),
                      replace(h, output=replace(h.output, edits=(None, None)))):
            r = self.check(batch=(first, self.batch[1]))
            self.assertEqual((r.outcome, r.rows, r.authority), ('incomplete', (), 'none'))
            self.assertEqual(r.completing_layouts, ())
        short = self.check(batch=self.batch[:1])
        self.assertEqual((short.outcome, short.completing_layouts), ('incomplete', ()))
        self.assertEqual(self.calls, [])

    def test_invalid_envelopes_and_header_geometry(self):
        for x in (True, -1, 2**63, 1.5):
            with self.assertRaises(ValueError):
                self.check(cap=x)
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, file_length=x))
        for x in (True, 0, 2048, 12288, 2**25, 4096.0):
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, alignment=x))
        for changes in (dict(start=self.base-4096), dict(start=self.base+1), dict(length=0),
                        dict(length=2**63-self.base), dict(serial=True), dict(serial=2**64),
                        dict(digest=b'bad'), dict(head='short')):
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, catalogs=(replace(self.points[0], **changes),
                                                           *self.points[1:])))
        for points in (list(self.points), self.points+self.points[:1]):
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, catalogs=points))
        with self.assertRaises(ValueError):
            self.check(first=replace(self.h, file_length=self.h.file_length-1))
        with self.assertRaises(ValueError):
            self.check(batch=self.batch[::-1])
        self.assertEqual(self.calls, [])

    def test_all_disk_alignments(self):
        for a in ALIGNMENTS:
            start = max(self.base, a)
            points = tuple(replace(p, start=start+2*i*a) for i, p in enumerate(self.points))
            h = replace(self.h, alignment=a, catalogs=points, file_length=start+self.a)
            self.assertEqual(self.check(first=h, cap=2**63-1).rows[0].completed, 2)

    def test_reject_invalid_tail_even_after_admission_refusal(self):
        for i, changes in [(0, dict(head=tag(97))), (2, dict(head=tag(98))),
                           (2, dict(serial=10)), (2, dict(start=self.base+5*self.a))]:
            points = list(self.points)
            points[i] = replace(points[i], **changes)
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, catalogs=tuple(points)), cap=0)
        a, b = self.h.output.edits
        for tail in (replace(b, before=tag(99)), replace(b, after=a.before),
                     replace(b, outputs=a.outputs)):
            with self.assertRaises(ValueError):
                self.check(first=replace(self.h, output=replace(self.h.output, edits=(a, tail))), cap=0)
        self.assertNotIn('release', self.calls)

    def test_exact_confirmation_both_stages(self):
        for refused in ('start', 'release'):
            calls = []

            def deny(stage, q, batch):
                calls.append(stage)
                return 1 if stage == refused else True

            with self.assertRaises(PermissionError):
                compare_aligned_outputs(self.q, self.batch, confirm=deny)
            self.assertEqual(calls, ['start'] if refused == 'start' else ['start', 'release'])
        altered = replace(self.h, file_length=self.h.file_length+1)
        with self.assertRaises(PermissionError):
            compare_aligned_outputs(self.q, (altered, self.batch[1]),
                                    confirm=lambda stage, q, hs: (q, hs) == (self.q, self.batch))

    def test_real_trace_and_measured_catalogs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        histories = []
        for i, layout in enumerate(self.q.output.layouts):
            with Package.create(root/layout, package_id='demo', alignment=4096) as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', b'x', layout=layout)

                def point():
                    serial, _, start, n, _, head, digest = p.volume.latest()
                    return CatalogPoint(serial, head, start, n, digest)

                points = [point()]
                initial = (root/layout).stat().st_size
                edits = []
                for identity, data in zip(self.q.output.edits, (b'a', b'b')):
                    pin = Pin(p.head, 'x', 'native', rev)
                    req = TraceRequest('demo', pin, layout, 'append', (data,),
                                       Limits(16, 65536, 16, 65536), 128, 65536)
                    t = publish_traced_edit(p, req, max_emissions=16)
                    edits.append(Edit(identity, pin.generation, t.after.generation, t.outputs))
                    rev = t.after.revision
                    points.append(point())
                receipt = Receipt(tag(0), layout, tag(50+i), tuple(edits))
                histories.append(AlignedHistory(receipt, 4096, initial, tuple(points)))
        batch = tuple(histories)
        ends = [(root/l).stat().st_size for l in self.q.output.layouts]
        result = self.check(batch=batch, cap=max(ends), limits=req.limits)
        self.assertEqual([(r.completed, r.file_length) for r in result.rows], [(2, n) for n in ends])

    def _sparse_write_histories(self, alignment, limits):
        root = Path(self.enterContext(TemporaryDirectory()))
        media = b'm' * 70000
        widget = b'{"v":0}'
        offset = widget.index(b'0')

        histories = []
        for i, layout in enumerate(self.q.output.layouts):
            with Package.create(root/layout, package_id='demo', alignment=alignment) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('media', media, layout='stream')
                    rev = w.put('widget', widget, layout=layout)

                def point():
                    serial, _, start, n, _, head, digest = p.volume.latest()
                    return CatalogPoint(serial, head, start, n, digest)

                points = [point()]
                initial = (root/layout).stat().st_size
                edits = []
                for identity, value in zip(self.q.output.edits, (b'1', b'0')):
                    pin = Pin(p.head, 'widget', 'native', rev)
                    if value == b'0':
                        # Preserve the exact pre-reversion catalog for both cap trials.
                        copyfile(root/layout, root/'before')
                    req = TraceRequest('demo', pin, layout, 'sparse_write', (offset, value),
                                       limits, 128, 65536, max_nodes=4096, max_rebuild_edges=4096)
                    t = publish_traced_edit(p, req, max_emissions=16)
                    edits.append(Edit(identity, pin.generation, t.after.generation, t.outputs))
                    points.append(point())
                    rev = t.after.revision
                self.assertTrue(t.outputs)
                self.assertFalse(any(emission.new for emission in t.outputs))
                receipt = Receipt(tag(0), layout, tag(alignment+i), tuple(edits))
                histories.append(AlignedHistory(receipt, alignment, initial, tuple(points)))
            with Package.open(root/layout) as reopened:
                for catalog, expected in zip(points, (widget, b'{"v":1}', widget)):
                    for name, data in (('widget', expected), ('media', media)):
                        resource = reopened.resolve(name, at=catalog.head)
                        self.assertEqual(resource.read(0, resource.size), data)
            end = (root/layout).stat().st_size
            for cap in (end, end-1):
                copyfile(root/'before', root/'trial')
                with Package.open(root/'trial', writable=True) as trial:
                    if cap == end:
                        publish_traced_edit(trial, req, max_emissions=16, max_file_bytes=cap)
                    else:
                        with self.assertRaisesRegex(ValueError, 'file byte limit'):
                            publish_traced_edit(trial, req, max_emissions=16, max_file_bytes=cap)
                with Package.open(root/'trial') as trial:
                    trial.verify(expected=points[2 if cap == end else 1].head)
                self.assertLessEqual((root/'trial').stat().st_size, cap)
        batch = tuple(histories)
        ends = tuple((root/layout).stat().st_size for layout in self.q.output.layouts)
        return batch, ends

    def test_sparse_write_widget_revert_and_measured_catalogs(self):
        self.q = replace(self.q, output=replace(self.q.output, layouts=('stream', 'grouped', 'paged')))
        limits = Limits(16, 65536, 16, 65536)
        small, small_ends = self._sparse_write_histories(4096, limits)
        large, large_ends = self._sparse_write_histories(65536, limits)
        for left, right in zip(small, large):
            self.assertEqual(tuple(e.outputs for e in left.output.edits),
                             tuple(e.outputs for e in right.output.edits))
        for batch, ends in ((small, small_ends), (large, large_ends)):
            for cap in dict.fromkeys(ends):
                with self.subTest(alignments=tuple(h.alignment for h in batch), cap=cap):
                    report = self.check(batch=batch, cap=cap, limits=limits)
                    self.assertEqual(report.completing_layouts,
                                     tuple(layout for layout, end in zip(self.q.output.layouts, ends)
                                           if end <= cap))
        mixed = (small[0], large[1], large[2]), (small_ends[0], large_ends[1], large_ends[2])
        for batch, ends in ((small, small_ends), (large, large_ends), mixed):
            with self.subTest(alignments=tuple(h.alignment for h in batch)):
                for i, end in enumerate(ends):
                    exact = self.check(batch=batch, cap=end, limits=limits).rows[i]
                    self.assertEqual((exact.completed, exact.stage, exact.first_refusal),
                                     (2, 'complete', None))
                    short = self.check(batch=batch, cap=end-1, limits=limits).rows[i]
                    self.assertEqual((short.completed, short.stage, short.first_refusal),
                                     (1, 'catalog', 2))
                    self.assertEqual((exact.minimum_file_bytes, exact.peak_edit), (end, 2))
                    self.assertEqual((short.minimum_file_bytes, short.peak_edit), (end, 2))
