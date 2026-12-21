# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_sheet import Sheet
from ozma_sdk.delta_structure import create
from ozma_sdk.delta_xlsx import dependencies, export_xlsx

try:
    import openpyxl
except ImportError:
    openpyxl = None


class DeltaXlsx(unittest.TestCase):
    def setUp(self):
        block = create('r', [], [[['2', '=literal'], ['3', '4']]])['blocks'][0]
        self.sheet = Sheet({'resource_id': 'r', 'revision': 0, 'blocks': [block]}, block['id'])

    def test_dependencies_include_referenced_cells(self):
        self.assertEqual(
            dependencies(self.sheet, {'A2': '=SUM(A1:B1)'})[self.sheet.target('A2')],
            [self.sheet.target('A1'), self.sheet.target('B1')],
        )

    def test_reject_cycles_and_invalid_ranges(self):
        with self.assertRaises(ValueError):
            dependencies(self.sheet, {'A1': '=SUM(A1:A1)'})
        for formula in ('=SUM(A1:B2)+1', '=SUM(B2:A1)', '=SUM(A1:C2)'):
            with self.subTest(formula=formula), self.assertRaises(ValueError):
                dependencies(self.sheet, {'B2': formula})

    @unittest.skipIf(openpyxl is None, 'openpyxl is optional')
    def test_export_keeps_text_literal_and_types_exactly(self):
        data = export_xlsx(self.sheet, {'A1': 'integer', 'B1': 'text'}, {'B2': '=SUM(A1:A2)'})
        book = openpyxl.load_workbook(__import__('io').BytesIO(data), data_only=False)
        ws = book.active
        self.assertEqual(ws['A1'].value, 2)
        self.assertEqual(ws['B1'].value, '=literal')
        self.assertEqual(ws['B1'].data_type, 's')
        self.assertEqual(ws['B2'].data_type, 'f')
        self.assertEqual(ws['B2'].value, '=SUM(A1:A2)')

    @unittest.skipIf(openpyxl is None, 'openpyxl is optional')
    def test_integer_precision_is_strict(self):
        with self.assertRaises(ValueError):
            export_xlsx(self.sheet, {'B1': 'integer'}, {})


if __name__ == '__main__':
    unittest.main()
