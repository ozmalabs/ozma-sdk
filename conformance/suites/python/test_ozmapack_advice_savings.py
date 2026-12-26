# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest
from unittest.mock import patch

from ozma_sdk.ozmapack_layout_advice import advise_layout
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from test_ozmapack_layout_advice import fixture, LIMITS
from test_ozmapack_layouts import MemoryPack


class AdviceSavings(unittest.TestCase):
    def setUp(self):
        self.p = self.enterContext(MemoryPack())
        self.args = fixture(self.p)
        self.alt, self.current = self.args['measurements']

    def advise(self, **changes):
        result = advise_layout(self.p, **(self.args | changes))
        self.assertEqual(result.authority, 'none')
        return result

    def test_units_and_inclusive_integer_boundary(self):
        for objective in ('scan_calls', 'edit_bytes', 'retained_bytes'):
            current = replace(self.current, scan_calls=17, edit_bytes=100+self.args['max_new_bytes'])
            alt = replace(self.alt, scan_calls=2)
            opts = dict(objective=objective, measurements=[alt, current])
            gain = {'scan_calls': 15, 'edit_bytes': current.edit_bytes-10, 'retained_bytes': 90}[objective]
            original = self.advise(**opts)
            self.assertEqual(original, self.advise(minimum_savings=None, **opts))
            self.assertEqual(original.outcome, 'alternative')
            self.assertIsNone(original.reason)
            for floor in (0, gain-1, gain):
                self.assertEqual(self.advise(minimum_savings=floor, **opts),
                                 replace(original, reason='minimum savings met'))
            self.assertEqual(self.advise(minimum_savings=gain+1, **opts),
                             replace(original, outcome='keep', selected='stream', reason='below minimum savings'))
        high = 2**63-1
        rows = [replace(self.alt, edit_bytes=1), replace(self.current, edit_bytes=high)]
        self.assertEqual(self.advise(measurements=rows, minimum_savings=high-1).selected, 'paged')
        self.assertEqual(self.advise(measurements=rows, minimum_savings=high).selected, 'stream')

    def test_excluded_incumbent_is_not_a_savings_comparison(self):
        rows = [replace(self.alt, scan_calls=1, edit_bytes=999), self.current]
        result = self.advise(measurements=rows, max_scan_calls=1, minimum_savings=2**63-1)
        self.assertEqual((result.outcome, result.selected, result.reason),
                         ('alternative', 'paged', 'current layout infeasible'))
        self.assertEqual(result.rows[1].excluded_by, ('scan_calls',))
        self.assertGreater(result.rows[0].value, result.rows[1].value)
        for opts in (dict(max_scan_calls=0), dict(measurements=[]), dict(max_operations=1),
                     dict(max_gap_bytes=0), dict(objective='scan_calls')):
            self.assertEqual(self.advise(**opts), self.advise(minimum_savings=999, **opts))

    def test_ties_precede_floor(self):
        extra = estimate_relayout(self.p, self.p.id, self.args['pin'], layout='grouped', **LIMITS)
        grouped = replace(self.alt, layout='grouped', target_root=extra.root, scan_calls=1)
        for current, ceiling in ((self.current, 17), (self.current, 1), (replace(self.current, edit_bytes=10), 17)):
            opts = dict(measurements=[grouped, current, replace(self.alt, scan_calls=1)],
                        layouts=('paged', 'stream', 'grouped'), max_new_bytes=100000, max_scan_calls=ceiling)
            result = self.advise(**opts)
            self.assertEqual(result.outcome, 'tied')
            self.assertIsNone(result.selected)
            for floor in (0, 999):
                self.assertEqual(result, self.advise(minimum_savings=floor, **opts))

    def test_invalid_floors_before_fetch_and_stale_inputs(self):
        with patch.object(self.p, 'block', side_effect=AssertionError('early fetch')):
            for bad in (-1, True, False, 1.0, '1', 2**63):
                with self.assertRaisesRegex(ValueError, 'invalid count'):
                    self.advise(minimum_savings=bad)
        with self.assertRaisesRegex(ValueError, 'measurement target mismatch'):
            self.advise(minimum_savings=999, measurements=[replace(self.alt, target_root='0'*64), self.current])
        with self.p.workspace(expected=self.p.head) as w:
            w.put('other', b'x')
        with self.assertRaisesRegex(ValueError, 'stale catalog head'):
            self.advise(minimum_savings=999)
