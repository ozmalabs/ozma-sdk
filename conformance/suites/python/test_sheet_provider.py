# SPDX-License-Identifier: MIT
import importlib.util
import unittest

from ozma_sdk.delta_sheet import Sheet
from ozma_sdk.delta_structure import create
from ozma_sdk.delta_xlsx import export_xlsx
from ozma_sdk.sheet_provider import make


@unittest.skipUnless(
    importlib.util.find_spec('openpyxl') and importlib.util.find_spec('defusedxml'),
    'optional workbook support',
)
class SheetProvider(unittest.TestCase):
    def test_inspect_exported_sheet_without_evaluating_formula(self):
        block = create('r', [], [[['7', '=literal'], ['', '4']]])['blocks'][0]
        sheet = Sheet({'resource_id': 'r', 'revision': 0, 'blocks': [block]}, block['id'])
        data = export_xlsx(sheet, {'A1': 'integer'}, {'B2': '=SUM(A1:A1)'})
        provider = make()
        self.assertEqual(provider.name, 'xlsx')
        self.assertEqual(provider.operations, {})
        result = provider.inspect(data)
        self.assertEqual(result['sheet'], [['7', '=literal'], ['', '=SUM(A1:A1)']])
        self.assertEqual(result['formulas'], {'B2': '=SUM(A1:A1)'})

    def test_reject_unsupported_zip(self):
        with self.assertRaises(ValueError):
            make().inspect(b'not an xlsx')


if __name__ == '__main__':
    unittest.main()
