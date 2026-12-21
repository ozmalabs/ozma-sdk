# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_capacity import capacity


class DeltaCapacity(unittest.TestCase):
    def setUp(self):
        self.plan = {
            'title': 'p',
            'nodes': {
                'a': {'parents': [], 'duration': 2, 'assignee': 'pool', 'capability': 'x'},
                'b': {'parents': ['a'], 'duration': 1, 'assignee': 'pool', 'capability': 'x'},
            },
        }
        self.team = {
            'version': 1,
            'members': {
                'alice': {'capabilities': ['x'], 'active': True},
                'bob': {'capabilities': ['x'], 'active': True},
            },
            'pools': {'pool': ['bob', 'alice']},
        }

    def test_deterministic_schedule_cost_and_ranges(self):
        result = capacity(
            self.plan, self.team, rates={'alice': 3, 'bob': 1}, budget=4, ranges={'a': [1, 3], 'b': [1, 2]}
        )
        self.assertEqual(
            result,
            {
                'dates': {
                    'a': {'start': 0, 'end': 2, 'principal': 'alice'},
                    'b': {'start': 2, 'end': 3, 'principal': 'alice'},
                },
                'duration': 3,
                'cost': 9,
                'over_budget': True,
                'optimistic': 2,
                'pessimistic': 5,
            },
        )

    def test_unavailable_delays_and_rejects_invalid_inputs(self):
        result = capacity(
            self.plan, self.team, rates={'alice': 1, 'bob': 1}, budget=9, unavailable={'alice': [0, 1]}
        )
        self.assertEqual(result['dates']['a']['principal'], 'bob')
        self.assertEqual(result['dates']['a']['start'], 0)
        with self.assertRaises(ValueError):
            capacity(self.plan, self.team, rates={'alice': True, 'bob': 1}, budget=9)
        with self.assertRaises(ValueError):
            capacity(self.plan, self.team, rates={'alice': 1, 'bob': 1}, budget=-1)
        with self.assertRaises(ValueError):
            capacity(self.plan, self.team, rates={'alice': 1, 'bob': 1}, budget=9, ranges={'a': [3, 1]})


if __name__ == '__main__':
    unittest.main()
