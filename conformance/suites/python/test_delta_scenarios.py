# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_scenarios import compare, fork, merge


class DeltaScenarios(unittest.TestCase):
    def setUp(self):
        self.plan = {
            'title': 'Plan',
            'nodes': {
                'a': {'parents': [], 'duration': 2, 'assignee': 'p', 'capability': 'build'},
                'b': {'parents': ['a'], 'duration': 1, 'assignee': 'p', 'capability': 'build'},
            },
        }
        self.team = {'version': 1, 'members': {'p': {'capabilities': ['build'], 'active': True}}, 'pools': {}}

    def test_fork_is_detached_and_validated(self):
        clone = fork(self.plan)
        self.assertEqual(clone, self.plan)
        self.assertIsNot(clone, self.plan)
        clone['nodes']['a']['parents'].append('b')
        self.assertEqual(self.plan['nodes']['a']['parents'], [])
        with self.assertRaises(ValueError):
            fork({'title': '', 'nodes': {}})

    def test_compare_maps_names_to_capacity(self):
        result = compare({'base': self.plan}, self.team, rates={'p': 3}, budget=20)
        self.assertEqual(set(result), {'base'})
        self.assertEqual(result['base']['cost'], 9)

    def test_merge_disjoint_and_identical_edits(self):
        left = fork(self.plan)
        left['title'] = 'Left'
        right = fork(self.plan)
        right['nodes']['a']['duration'] = 4
        merged = merge(self.plan, left, right)
        self.assertEqual(merged['title'], 'Left')
        self.assertEqual(merged['nodes']['a']['duration'], 4)
        self.assertEqual(merge(self.plan, left, left), left)

    def test_merge_rejects_conflicts_and_invalid_combined_dag(self):
        left, right = fork(self.plan), fork(self.plan)
        left['nodes']['a']['duration'] = 3
        right['nodes']['a']['duration'] = 4
        with self.assertRaises(ValueError):
            merge(self.plan, left, right)
        left, right = fork(self.plan), fork(self.plan)
        del left['nodes']['a']
        right['nodes']['a']['duration'] = 5
        with self.assertRaises(ValueError):
            merge(self.plan, left, right)
        base = {
            'title': 'DAG',
            'nodes': {
                'a': {'parents': [], 'duration': 1, 'assignee': 'p', 'capability': 'build'},
                'b': {'parents': [], 'duration': 1, 'assignee': 'p', 'capability': 'build'},
            },
        }
        left, right = fork(base), fork(base)
        left['nodes']['a']['parents'] = ['b']
        right['nodes']['b']['parents'] = ['a']
        with self.assertRaises(ValueError):
            merge(base, left, right)


if __name__ == '__main__':
    unittest.main()
