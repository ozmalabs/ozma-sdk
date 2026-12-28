# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest

from ozma_sdk.ozmapack import CHUNK, _leaf
from ozma_sdk.ozmapack_output_comparison import (
    Edit, Emission, Limits, Receipt, Request, compare_output_histories)


def key(i):
    return f'{i:064x}'


class OutputHistories(unittest.TestCase):
    def setUp(self):
        self.limits = Limits(2, 6, 1, 3)
        self.q = Request(key(0), (key(1), key(2)), ('stream', 'paged'), self.limits)
        new = Emission(key(3), True, 3)
        hit = replace(new, new=False)
        self.a = Edit(key(1), key(10), key(11), (new, hit, hit))
        self.b = Edit(key(2), key(11), key(12), (hit, replace(new, key=key(4)), hit))
        self.rows = tuple(Receipt(key(0), layout, key(20+i), (self.a, self.b))
                          for i, layout in enumerate(self.q.layouts))

    def check(self, q=None, rows=None):
        return compare_output_histories(self.q if q is None else q, self.rows if rows is None else rows,
                                        confirm=lambda *_: True)

    def test_exact_reset_repeated_and_earlier_hits(self):
        report = self.check()
        self.assertEqual((report.request, report.outcome, report.authority), (self.q, 'complete', 'none'))
        self.assertEqual([(r.layout, r.completed, r.first_refusal) for r in report.rows],
                         [('stream', 2, None), ('paged', 2, None)])
        for field, index in [('max_comparisons', 3), ('max_comparison_bytes', 3),
                             ('max_new_blocks', 1), ('max_new_bytes', 1)]:
            caps = replace(self.limits, **{field: getattr(self.limits, field)-1})
            result = self.check(replace(self.q, limits=caps))
            self.assertEqual(result.outcome, 'infeasible')
            for row in result.rows:
                self.assertEqual((row.completed, row.first_refusal, row.emission, row.limit), (0, 1, index, field))

    def test_emission_order_and_count_before_bytes(self):
        q = replace(self.q, limits=Limits(0, 0, 0, 0))
        empty = replace(self.a, outputs=())
        rows = tuple(replace(r, edits=(empty, replace(self.b, outputs=outputs)))
                     for r, outputs in zip(self.rows, (self.b.outputs, self.b.outputs[1:]+self.b.outputs[:1])))
        report = self.check(q, rows)
        self.assertEqual([(r.first_refusal, r.emission, r.limit) for r in report.rows],
                         [(2, 1, 'max_comparisons'), (2, 1, 'max_new_blocks')])

    def test_second_edit_repeated_hit_fails_only_there(self):
        q = replace(self.q, limits=replace(self.limits, max_comparisons=1))
        hit = self.b.outputs[0]
        rows = tuple(replace(r, edits=(replace(self.a, outputs=()),
                                        replace(self.b, outputs=(hit, hit))))
                     for r in self.rows)
        report = self.check(q, rows)
        self.assertEqual([(r.completed, r.first_refusal, r.emission, r.limit) for r in report.rows],
                         [(1, 2, 2, 'max_comparisons')] * 2)

    def test_empty_records_charge_count_and_keep_both_rows(self):
        q = replace(self.q, limits=Limits(0, 0, 1, 0))
        zero = Emission(_leaf(b''), True, 0)
        first = replace(self.a, outputs=(zero,))
        rows = tuple(replace(r, edits=(first, replace(self.b, outputs=out))) for r, out in
                     zip(self.rows, ((), (replace(zero, new=False),))))
        report = self.check(q, rows)
        self.assertEqual(report.outcome, 'complete')
        self.assertEqual([r.completed for r in report.rows], [2, 1])
        self.assertEqual(report.rows[1].limit, 'max_comparisons')

    def test_impossible_record_sizes(self):
        x, y = self.rows
        for digest, size in ((key(42), 0), (_leaf(b''), 1), (key(42), CHUNK+1)):
            bad = replace(self.a, outputs=(Emission(digest, True, size),))
            with self.assertRaises(ValueError):
                self.check(rows=(replace(x, edits=(bad, self.b)), y))

    def test_shared_content_size_and_independent_presence(self):
        x, y = self.rows
        def with_hit(size):
            hit = Emission(key(3), False, size)
            return replace(y, edits=(replace(self.a, outputs=(hit,)), replace(self.b, outputs=())))
        self.assertEqual(self.check(rows=(x, with_hit(3))).outcome, 'complete')
        with self.assertRaisesRegex(ValueError, 'inconsistent record size'):
            self.check(rows=(x, with_hit(4)))

    def test_missing_withholds_every_row(self):
        x, y = self.rows
        for rows in [(x,), (None, y), (x, replace(y, edits=(self.a,))),
                     (x, replace(y, edits=(self.a, None))),
                     (x, replace(y, edits=(self.a, replace(self.b, outputs=None))))]:
            result = self.check(rows=rows)
            self.assertEqual((result.outcome, result.rows, result.authority), ('incomplete', (), 'none'))

    def test_invalid_history_even_after_refusal(self):
        x, y = self.rows
        q = replace(self.q, limits=Limits(0, 0, 0, 0))
        for b in (replace(self.b, before=key(8)), replace(self.b, identity=self.a.identity),
                  replace(self.b, after=self.a.before), replace(self.b, outputs=self.a.outputs),
                  replace(self.b, outputs=(Emission(key(3), False, 4),)),
                  replace(self.b, outputs=(Emission(key(4), 1, 0),)),
                  replace(self.b, outputs=(Emission(key(4), True, -1),))):
            with self.assertRaises(ValueError):
                self.check(q, (x, replace(y, edits=(self.a, b))))

    def test_missing_record_after_first_refusal_withholds_history(self):
        x, y = self.rows
        q = replace(self.q, limits=Limits(0, 0, 0, 0))
        partial = replace(self.b, outputs=self.b.outputs[:2] + (None,))
        report = self.check(q, (x, replace(y, edits=(self.a, partial))))
        self.assertEqual((report.outcome, report.rows), ('incomplete', ()))

    def test_scope_layout_provenance_and_bounds(self):
        x, y = self.rows
        for rows in [(y, x), (x, replace(y, scope=key(99))), (x, replace(y, provenance=x.provenance)),
                     (x, replace(y, edits=(replace(self.a, outputs=self.a.outputs*1366), self.b))),
                     (x, y, y), [x, y]]:
            with self.assertRaises(ValueError):
                self.check(rows=rows)
        for q in (replace(self.q, layouts=('paged', 'paged')), replace(self.q, edits=(key(1),)*2),
                  replace(self.q, edits=tuple(map(key, range(129)))),
                  *(replace(self.q, limits=Limits(v, 0, 0, 0)) for v in (True, -1, 2**63, None))):
            with self.assertRaises(ValueError):
                self.check(q)

    def test_combined_trace_limit(self):
        q = replace(self.q, edits=tuple(map(key, range(9))))
        full = (Emission(_leaf(b''), False, 0),)*4096
        edits = tuple(Edit(k, key(i), key(i+1), full if i < 8 else ()) for i, k in enumerate(q.edits))
        x, y = (replace(r, edits=edits) for r in self.rows)
        self.assertEqual(self.check(q, (x, y)).outcome, 'infeasible')
        extra = replace(y, edits=edits[:-1]+(replace(edits[-1], outputs=full[:1]),))
        with self.assertRaisesRegex(ValueError, 'observation limit'):
            self.check(q, (x, extra))

    def test_exact_confirmation_at_both_boundaries(self):
        events = []
        def confirm(stage, q, rows):
            events.append(stage)
            return q == self.q and rows == self.rows
        compare_output_histories(self.q, self.rows, confirm=confirm)
        self.assertEqual(events, ['start', 'release'])
        with self.assertRaises(PermissionError):
            compare_output_histories(replace(self.q, limits=Limits(0, 0, 0, 0)), self.rows, confirm=confirm)
        for stage in ('start', 'release'):
            with self.assertRaises(PermissionError):
                compare_output_histories(self.q, self.rows, confirm=lambda s, *_: 1 if s == stage else True)

    def test_crossing_write_changes_eligible_layout(self):
        from hashlib import shake_256
        from ozma_sdk.ozmapack_dependencies import Pin
        from ozma_sdk.ozmapack_output_trace import TraceRequest, publish_traced_edit
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ozma_sdk import Package

        block = shake_256(b'base').digest(CHUNK)
        offset, data = CHUNK - 37, block * 2 + b'end'
        before = block * 3
        after = before[:offset] + data + before[offset + len(data):]
        layouts = ('stream', 'grouped', 'paged')
        budgets = (Limits(0, 0, 4, 196845), Limits(3, 49152, 11, 99565), Limits(15, 61440, 22, 77553))
        source = dict(max_nodes=512, max_edges=1024, max_rebuild_edges=1024, max_leaf_bytes=len(before))
        receipts = []
        for i, layout in enumerate(layouts):
            with TemporaryDirectory() as tmp, Package.create(Path(tmp)/'pack') as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('x', block, layout=layout)
                with p.workspace(expected=p.head) as w:
                    rev = w.bounded_append('x', block * 2, layout=layout, expected=rev,
                                           max_edges=256, max_leaf_bytes=CHUNK)
                method = layout + '_sparse_write'
                for pos, buf in ((CHUNK+809, b'!'), (2*CHUNK+809, b'!'), (CHUNK, block * 2)):
                    with p.workspace(expected=p.head) as w:
                        rev = getattr(w, method)('x', pos, buf, expected=rev, **source)
                head = p.head
                self.assertEqual(p.resolve('x').read(0, len(before)), before)
                pin = Pin(head, 'x', 'native', rev)
                q = TraceRequest(p.id, pin, layout, 'sparse_write', (offset, data), budgets[i], **source)
                trace = publish_traced_edit(p, q, max_emissions=40)
                self.assertEqual(p.resolve('x').read(0, len(after)), after)
                edit = Edit(key(1), trace.before.generation, trace.after.generation, trace.outputs)
                receipts.append(Receipt(key(0), layout, key(20+i), (edit,)))
        for target, limits in zip(layouts, budgets):
            request = Request(key(0), (key(1),), layouts, limits)
            report = self.check(request, tuple(receipts))
            self.assertEqual([r.layout for r in report.rows if r.completed], [target])

    def test_minimum_limits_componentwise_maxima(self):
        first = replace(self.a, outputs=(self.a.outputs[0],))
        hit = self.b.outputs[0]
        second = replace(self.b, outputs=(hit, hit))
        rows = tuple(replace(r, edits=(first, second)) for r in self.rows)
        minimum = Limits(2, 6, 1, 3)
        report = self.check(replace(self.q, limits=minimum), rows)
        self.assertEqual([row.minimum_limits for row in report.rows], [minimum]*2)
        self.assertEqual((report.outcome, [r.completed for r in report.rows]), ('complete', [2, 2]))
        for field in ('max_comparisons', 'max_comparison_bytes', 'max_new_blocks', 'max_new_bytes'):
            caps = replace(minimum, **{field: getattr(minimum, field) - 1})
            result = self.check(replace(self.q, limits=caps), rows)
            self.assertEqual(result.outcome, 'infeasible')
            self.assertEqual(len(result.rows), 2)
            self.assertTrue(all(r.first_refusal is not None for r in result.rows))
            self.assertEqual([row.minimum_limits for row in result.rows], [minimum]*2)
        missing = replace(rows[0], edits=(first, replace(second, outputs=None)))
        self.assertEqual(self.check(rows=(missing, rows[1])).rows, ())

    def test_minimum_limits_distinguish_count_and_byte_peaks(self):
        small = Emission(key(70), False, 1)
        large = Emission(key(71), False, 17)
        edits = (replace(self.a, outputs=(small, small)), replace(self.b, outputs=(large,)))
        empty = tuple(replace(e, outputs=()) for e in edits)
        report = self.check(rows=(replace(self.rows[0], edits=edits), replace(self.rows[1], edits=empty)))
        self.assertEqual([r.minimum_limits for r in report.rows], [Limits(2, 17, 0, 0), Limits(0, 0, 0, 0)])
