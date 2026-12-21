# SPDX-License-Identifier: MIT
import copy
import unittest

from ozma_sdk.delta_blocks import ids, rearrange
from ozma_sdk.delta_structure import create


class DeltaBlocks(unittest.TestCase):
    def setUp(self):
        self.state = create('resource', ['A', 'B', 'C'], [])
        self.a, self.b, self.c = [block['id'] for block in self.state['blocks']]

    def test_ids_includes_nested_cells_and_rearrange_preserves_input(self):
        table_state = create('resource', [], [[['x']]])
        table = table_state['blocks'][0]
        self.assertEqual(ids(table_state), {table['id'], table['rows'][0][0]['id']})
        original = copy.deepcopy(self.state)
        result = rearrange(self.state, [{'op': 'move', 'id': self.c, 'before': self.a}])
        self.assertEqual([b['id'] for b in result['blocks']], [self.c, self.a, self.b])
        self.assertEqual(result['revision'], 1)
        self.assertEqual(self.state, original)

    def test_insert_delete_batch_and_validation(self):
        new = {'id': 'new', 'kind': 'paragraph', 'text': 'N'}
        result = rearrange(
            self.state,
            [
                {'op': 'insert', 'block': new, 'before': self.b},
                {'op': 'delete', 'id': self.a},
            ],
        )
        self.assertEqual([b['id'] for b in result['blocks']], ['new', self.b, self.c])
        self.assertEqual(result['revision'], 1)
        bad = [
            [{'op': 'move', 'id': 'missing', 'before': None}],
            [{'op': 'delete', 'id': self.a}, {'op': 'delete', 'id': self.a}],
            [{'op': 'insert', 'block': {'id': self.a, 'kind': 'paragraph', 'text': 'X'}, 'before': None}],
            [
                {
                    'op': 'insert',
                    'block': {'id': 'bad', 'kind': 'paragraph', 'text': 'X', 'extra': 1},
                    'before': None,
                }
            ],
            [{'op': 'move', 'id': self.a, 'before': self.a}],
            [{'op': 'move', 'id': self.c, 'before': None}],
        ]
        for operations in bad:
            with self.subTest(operations=operations), self.assertRaises(ValueError):
                rearrange(self.state, operations)


if __name__ == '__main__':
    unittest.main()
