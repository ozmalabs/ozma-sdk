# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_layout_advice as advice
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout_comparison import compare_layouts
from ozma_sdk.ozmapack_relayout_estimate import estimate_aligned_relayout
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=1000000, max_blocks=1024, max_operations=4096)


def fixture(p):
    with p.workspace(expected=p.head) as w:
        rev = w.put('x', b'item'*16385, rep='raw')
    pin = Pin(p.head, 'x', 'raw', rev)
    order = ('paged', 'stream')
    c = compare_layouts(p, p.id, pin, expected_head=p.head, layouts=order, **LIMITS)
    v = p.volume
    volume = (v.alignment, v.serial, v.end) if v else None
    obs = [advice.TraceMeasurement(p.id, p.head, pin, x.estimate.layout, x.estimate.root,
                                   'a'*64, volume, calls, edits)
           for x, calls, edits in zip(c.options, (17, 2), (10, 100))]
    return dict(expected_package=p.id, pin=pin, expected_head=p.head, layouts=order, trace='a'*64,
                measurements=obs, objective='edit_bytes', max_scan_calls=17, max_conversion_bytes=65540,
                max_new_bytes=c.options[0].estimate.new_bytes, max_gap_bytes=None, **LIMITS)


class LayoutAdviceTests(unittest.TestCase):
    def test_outcomes_and_boundaries(self):
        with MemoryPack() as p:
            args = fixture(p)
            a, b = args['measurements']
            def run(**opts):
                result = advice.advise_layout(p, **(args | opts))
                self.assertEqual(result.authority, 'none')
                return result
            self.assertEqual(run().outcome, 'alternative')
            self.assertEqual(run().selected, 'paged')
            for key in ('max_scan_calls', 'max_conversion_bytes', 'max_new_bytes'):
                self.assertEqual(run(**{key: args[key]-1}).outcome, 'keep')
            self.assertEqual(run(objective='retained_bytes').selected, 'stream')
            self.assertEqual(run(objective='scan_calls').selected, 'stream')
            self.assertEqual(run(max_scan_calls=1).outcome, 'infeasible')
            for order in (args['layouts'], args['layouts'][::-1]):
                tied = run(layouts=order, measurements=[b, replace(a, edit_bytes=b.edit_bytes)])
                self.assertEqual((tied.outcome, tied.selected, tied.tied), ('tied', None, order))
            for opts in (dict(measurements=[b]), dict(measurements=[replace(a, scan_calls=None), b]),
                         dict(max_gap_bytes=0), dict(max_operations=0), dict(max_blocks=0), dict(max_bytes=1)):
                report = run(**opts)
                self.assertEqual(report.outcome, 'insufficient_evidence')
                self.assertFalse(report.selected or report.rows or report.comparison)
            with self.assertRaisesRegex(ValueError, 'include current'):
                run(layouts=['paged'], measurements=[a])

    def test_mismatches_and_strict_types(self):
        with MemoryPack() as p:
            args = fixture(p)
            a, b = args['measurements']
            for field, value in [('package_id', 'wrong'), ('catalog_head', 'b'*64), ('trace', 'b'*64),
                                 ('target_root', b.target_root), ('volume', (4096, 1, 1)),
                                 ('layout', 'grouped'), ('layout', 'stream'), ('scan_calls', True),
                                 ('edit_bytes', -1), ('edit_bytes', 1.0), ('scan_calls', 2**63)]:
                with self.subTest(field=field), self.assertRaises(ValueError):
                    advice.advise_layout(p, **(args | dict(measurements=[replace(a, **{field:value}), b])))
            for field, value in [('resource', 'y'), ('representation', 'native'), ('generation', '0'*64),
                                 ('revision', '0'*64)]:
                bad = replace(a, pin=replace(a.pin, **{field:value}))
                with self.assertRaises(ValueError):
                    advice.advise_layout(p, **(args | dict(measurements=[bad, b])))
            for changes in (dict(objective='weighted'), dict(max_scan_calls=True), dict(max_gap_bytes=-1),
                            dict(layouts=['stream', 'stream']), dict(trace=''), dict(max_operations=262145)):
                with self.assertRaises(ValueError):
                    advice.advise_layout(p, **(args | changes))
            with p.workspace(expected=p.head) as w:
                w.put('other', b'new head')
            with self.assertRaisesRegex(ValueError, 'stale catalog head'):
                advice.advise_layout(p, **args)
            with self.assertRaisesRegex(ValueError, 'stale pin'):
                advice.advise_layout(p, **(args | dict(expected_head=p.head)))

    def test_footprint_limits_and_race(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'volume'
            with Package.create(path, alignment=65536) as p:
                args = fixture(p) | dict(max_gap_bytes=1 << 24)
                result = advice.advise_layout(p, **args)
                fp = result.rows[0].footprint
                gaps = fp.block_gaps + fp.catalog_padding
                self.assertGreater(gaps, 0)
                self.assertEqual(advice.advise_layout(p, **(args | dict(max_gap_bytes=gaps))).outcome, 'alternative')
                self.assertEqual(advice.advise_layout(p, **(args | dict(max_gap_bytes=gaps-1))).outcome, 'keep')
                c = result.comparison
                for k, n in [('max_bytes', c.total_input_bytes), ('max_blocks', c.total_output_blocks),
                             ('max_operations', c.total_operations)]:
                    short = advice.advise_layout(p, **(args | {k: 2*n-1}))
                    self.assertEqual(short.outcome, 'insufficient_evidence')
                    self.assertIsNone(short.selected)
                with patch.object(advice, 'estimate_aligned_relayout', return_value=replace(fp, serial=fp.serial+1)):
                    with self.assertRaisesRegex(ValueError, 'inconsistent footprint'):
                        advice.advise_layout(p, **args)
                def race(*a, **kw):
                    row = estimate_aligned_relayout(*a, **kw)
                    if kw['layout'] == 'stream':
                        with Package.open(path, writable=True) as other:
                            with other.workspace(expected=other.head) as w:
                                w.put('new', b'commit')
                    return row
                with patch.object(advice, 'estimate_aligned_relayout', race), self.assertRaisesRegex(ValueError, 'stale'):
                    advice.advise_layout(p, **args)
