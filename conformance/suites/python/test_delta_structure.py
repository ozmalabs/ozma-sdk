# SPDX-License-Identifier: MIT
import copy
import unittest

from ozma_sdk.delta_structure import create, replace, targets, validate


class DeltaStructure(unittest.TestCase):
    def setUp(self):
        self.state = create('resource', ['Hello'], [[['A', 'B'], ['C', 'D']]])

    def test_create_and_targets(self):
        self.assertEqual(self.state['resource_id'], 'resource')
        self.assertEqual(self.state['revision'], 0)
        values = targets(self.state)
        self.assertEqual(sorted(values.values()), ['A', 'B', 'C', 'D', 'Hello'])
        self.assertEqual(len(values), len(set(values)))
        validate(self.state)

    def test_replace_is_atomic_independent_and_preserves_ids(self):
        initial = copy.deepcopy(self.state)
        values = targets(self.state)
        paragraph = next(key for key, value in values.items() if value == 'Hello')
        cell = next(key for key, value in values.items() if value == 'A')
        changed = replace(
            self.state,
            [
                {'target': paragraph, 'before': 'Hello', 'after': 'Hi'},
                {'target': cell, 'before': 'A', 'after': 'X'},
            ],
        )
        self.assertEqual(changed['revision'], 1)
        self.assertEqual(targets(changed)[paragraph], 'Hi')
        self.assertEqual(targets(changed)[cell], 'X')
        self.assertEqual(targets(self.state), values)
        self.assertEqual([b['id'] for b in changed['blocks']], [b['id'] for b in initial['blocks']])
        self.assertEqual(replace(changed, [])['revision'], 2)

    def test_rejects_malformed_duplicate_and_stale_edits(self):
        malformed = copy.deepcopy(self.state)
        malformed['blocks'][0]['id'] = malformed['blocks'][1]['rows'][0][0]['id']
        with self.assertRaises(ValueError):
            validate(malformed)
        malformed = copy.deepcopy(self.state)
        malformed['blocks'][1]['rows'][1].pop()
        with self.assertRaises(ValueError):
            validate(malformed)
        target = next(iter(targets(self.state)))
        bad_edits = [
            [{'target': target, 'before': 'wrong', 'after': 'x'}],
            [
                {'target': target, 'before': targets(self.state)[target], 'after': 'x'},
                {'target': target, 'before': targets(self.state)[target], 'after': 'y'},
            ],
            [{'target': 'missing', 'before': '', 'after': 'x'}],
        ]
        for edits in bad_edits:
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                replace(self.state, edits)
        self.assertEqual(self.state['revision'], 0)


if __name__ == '__main__':
    unittest.main()
