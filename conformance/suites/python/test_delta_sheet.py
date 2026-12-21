# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_sheet import Sheet
from ozma_sdk.delta_structure import create, replace


class DeltaSheet(unittest.TestCase):
    def setUp(self):
        self.state = create('r', [], [[['a', 'b'], ['c', '=SUM(A1:A2)']]])['blocks'][0]
        self.doc = {'resource_id': 'r', 'revision': 0, 'blocks': [self.state]}
        self.sheet = Sheet(self.doc, self.state['id'])

    def test_address_values_and_paste_edits(self):
        self.assertEqual(self.sheet.target('A1'), self.state['rows'][0][0]['id'])
        values = self.sheet.values()
        values[0][0] = 'changed'
        self.assertEqual(self.sheet.values()[0][0], 'a')
        edits = self.sheet.paste('A1', [['a', 'x'], ['d', '=SUM(A1:A2)']])
        self.assertEqual(
            edits,
            [
                {'target': self.state['rows'][0][1]['id'], 'before': 'b', 'after': 'x'},
                {'target': self.state['rows'][1][0]['id'], 'before': 'c', 'after': 'd'},
            ],
        )
        self.assertEqual(replace(self.doc, edits)['blocks'][0]['rows'][0][1]['text'], 'x')
        self.assertEqual(self.sheet.paste('A1', [['a']]), [])

    def test_bounds_types_shape_and_safe_csv(self):
        for address in ('A0', 'C1', 'A3', 'bad'):
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.sheet.target(address)
        for rows in ([['x'], []], [['x', 1]], [], 'x'):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.sheet.paste('A1', rows)
        with self.assertRaises(ValueError):
            self.sheet.paste('B2', [['x', 'y']])
        self.assertIn("'=SUM(A1:A2)", self.sheet.csv())


if __name__ == '__main__':
    unittest.main()
