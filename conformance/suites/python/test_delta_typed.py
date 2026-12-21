# SPDX-License-Identifier: MIT
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.delta_structure import create, replace
from ozma_sdk.delta_typed import calculate, cell_anchor, resolve
from ozma_sdk.ozma_delta import Conflict, Structured


class TypedReview(unittest.TestCase):
    def test_revision_and_receipt(self):
        from ozma_sdk.delta_sheet import Sheet

        with TemporaryDirectory() as tmp:
            initial = create('doc', [], [[['3', ''], ['2', '']]])
            key = initial['blocks'][0]['id']
            sheet = Sheet(initial, key)

            def reopen():
                return Structured(
                    Path(tmp) / 'doc', initial, authorize=lambda *_: True, validate=lambda _: True
                )

            binding = {key: {'types': {'A1': 'integer', 'A2': 'integer'}, 'formulas': {'B1': '=SUM(A1:A2)'}}}
            ident = reopen().propose('a', 0, [], bindings=binding, receipt='import')
            self.assertIsNone(reopen().typed_snapshot('reader')['bindings'])
            reopen().review('b', ident, True)
            self.assertEqual(reopen().propose('a', 0, [], bindings=binding, receipt='import'), ident)
            with self.assertRaises(Conflict):
                reopen().propose('a', 0, [], bindings={}, receipt='import')
            result = reopen().typed_snapshot('reader')
            self.assertEqual(result['calculation']['values'][sheet.target('B1')], 5)
            ident = reopen().propose('a', 1, sheet.paste('A1', [['8']]))
            reopen().review('b', ident, True)
            self.assertEqual(
                reopen().typed_snapshot('reader')['calculation']['values'][sheet.target('B1')], 10
            )


class TypedDelta(unittest.TestCase):
    def setUp(self):
        self.state = create('doc', [], [[['2', '3', '']]])
        self.table = self.state['blocks'][0]['id']
        self.bindings = {
            self.table: {'types': {'A1': 'integer', 'B1': 'integer'}, 'formulas': {'C1': '=SUM(A1:B1)'}}
        }

    def test_calculate(self):
        result = calculate(self.state, self.bindings)
        cell = self.state['blocks'][0]['rows'][0][2]['id']
        self.assertEqual(
            result,
            {
                'values': {cell: 5},
                'dependencies': {
                    cell: [
                        self.state['blocks'][0]['rows'][0][0]['id'],
                        self.state['blocks'][0]['rows'][0][1]['id'],
                    ]
                },
            },
        )

    def test_invalid_bindings(self):
        with self.assertRaises(ValueError):
            calculate(self.state, {})
        with self.assertRaises(ValueError):
            calculate(
                replace(
                    self.state,
                    [{'target': self.state['blocks'][0]['rows'][0][2]['id'], 'before': '', 'after': 'oops'}],
                ),
                self.bindings,
            )
        bad = {self.table: {'types': {'A1': 'mystery'}, 'formulas': {}}}
        with self.assertRaises(ValueError):
            calculate(self.state, bad)
        bad = {self.table: {'types': {}, 'formulas': {'C1': '=SUM(C1:C1)'}}}
        with self.assertRaises(ValueError):
            calculate(self.state, bad)

    def test_anchor(self):
        anchor = cell_anchor(self.state, self.table, 'A1')
        changed = replace(self.state, [{'target': anchor['cell_id'], 'before': '2', 'after': '9'}])
        self.assertEqual(resolve(changed, anchor), '9')
        with self.assertRaises(ValueError):
            resolve(changed, {**anchor, 'cell_id': 'missing'})
        with self.assertRaises(ValueError):
            resolve(changed, {**anchor, 'resource_id': 'another'})


if __name__ == '__main__':
    unittest.main()
