# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_difference import apply_difference, difference


class DeltaDifference(unittest.TestCase):
    def test_ordered_nested_changes_and_round_trip(self):
        before = {'keep': 1, 'nested': {'gone': None, 'value': 2}, 'array': [1]}
        after = {'keep': 1, 'nested': {'value': 3, 'added': None}, 'array': [1, 2]}
        edits = difference(before, after)
        self.assertEqual(
            edits,
            [
                {'path': ['nested', 'gone'], 'before': [None], 'after': []},
                {'path': ['nested', 'value'], 'before': [2], 'after': [3]},
                {'path': ['nested', 'added'], 'before': [], 'after': [None]},
                {'path': ['array'], 'before': [[1]], 'after': [[1, 2]]},
            ],
        )
        result = apply_difference(before, edits)
        self.assertEqual(result, after)
        self.assertIsNot(result, before)
        result['nested']['value'] = 9
        self.assertEqual(before['nested']['value'], 2)

    def test_boolean_integer_distinction_and_detached_edits(self):
        before = {'value': True, 'nested': {'x': []}}
        after = {'value': 1, 'nested': {'x': []}}
        edits = difference(before, after)
        self.assertEqual(len(edits), 1)
        self.assertEqual(apply_difference(before, edits), after)
        after['nested']['x'].append(4)
        self.assertEqual(edits[0]['after'], [1])
        self.assertEqual(before['nested']['x'], [])

    def test_root_replacement(self):
        self.assertEqual(apply_difference(None, difference(None, {'x': None})), {'x': None})

    def test_rejects_stale_duplicate_prefix_and_invalid_json(self):
        edit = {'path': ['x'], 'before': [1], 'after': [2]}
        for edits in ([edit], [edit, edit], [edit, {'path': ['x', 'y'], 'before': [], 'after': [3]}]):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                apply_difference({'x': 0}, edits)
        with self.assertRaises(ValueError):
            difference({'x': float('nan')}, {})
        with self.assertRaises(ValueError):
            apply_difference({}, [{'path': ['x'], 'before': [], 'after': [float('inf')]}])


if __name__ == '__main__':
    unittest.main()
