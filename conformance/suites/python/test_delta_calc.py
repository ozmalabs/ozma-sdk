# SPDX-License-Identifier: MIT
import importlib.util
import unittest

from ozma_sdk.delta_calc import evaluate, read_xlsx
from ozma_sdk.delta_structure import create, replace
from ozma_sdk.ozma_delta import Sheet, export_xlsx


class Calc(unittest.TestCase):
    def setUp(self):
        self.base = create('sheet', [], [[['4', 'true', ''], ['6', '=literal', '']]])
        self.key = self.base['blocks'][0]['id']
        self.sheet = Sheet(self.base, self.key)
        self.types = {'A1': 'integer', 'A2': 'integer', 'B1': 'boolean'}
        self.formulas = {'C1': '=SUM(A1:B2)', 'C2': '=SUM(A1:C1)'}

    def test_sum(self):
        result = evaluate(self.sheet, self.types, self.formulas)
        self.assertEqual(result[self.sheet.target('C2')], 14)
        with self.assertRaises(ValueError):
            evaluate(self.sheet, self.types, {'C1': '=SUM(C1:C2)'})

    @unittest.skipUnless(
        importlib.util.find_spec('openpyxl') and importlib.util.find_spec('defusedxml'),
        'optional workbook support',
    )
    def test_roundtrip(self):
        data = export_xlsx(self.sheet, self.types, self.formulas)
        edits, types, formulas = read_xlsx(data, self.sheet)
        self.assertEqual(len(edits), 2)
        self.assertEqual(formulas, self.formulas)
        updated = Sheet(replace(self.base, edits), self.key)
        self.assertEqual(evaluate(updated, types, formulas)[updated.target('C2')], 14)
        with self.assertRaises(ValueError):
            read_xlsx(
                data,
                Sheet(
                    self.base
                    | {'blocks': [dict(self.base['blocks'][0], rows=self.base['blocks'][0]['rows'][:1])]},
                    self.key,
                ),
            )
