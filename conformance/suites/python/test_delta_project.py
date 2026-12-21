# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_project import schedule, validate


class DeltaProject(unittest.TestCase):
    def setUp(self):
        self.project = {
            'title': 'plan',
            'nodes': {
                'build': {'parents': [], 'duration': 3, 'assignee': 'a', 'capability': 'build'},
                'test': {'parents': ['build'], 'duration': 2, 'assignee': 'b', 'capability': 'test'},
                'docs': {'parents': [], 'duration': 4, 'assignee': 'c', 'capability': 'write'},
            },
        }

    def test_schedule_and_progress(self):
        result = schedule(self.project, ['build'])
        self.assertEqual(
            result,
            {
                'order': ['build', 'docs', 'test'],
                'ready': ['docs', 'test'],
                'blocked': [],
                'critical_path': ['build', 'test'],
                'duration': 5,
                'dates': {
                    'build': {'start': 0, 'end': 3},
                    'docs': {'start': 0, 'end': 4},
                    'test': {'start': 3, 'end': 5},
                },
            },
        )

    def test_validation_and_satisfied_dependencies(self):
        self.assertIs(validate(self.project), self.project)
        with self.assertRaises(ValueError):
            schedule(self.project, ['test'])
        broken = {
            'title': 'x',
            'nodes': {
                'a': {'parents': ['b'], 'duration': 0, 'assignee': '', 'capability': ''},
                'b': {'parents': ['a'], 'duration': 0, 'assignee': '', 'capability': ''},
            },
        }
        with self.assertRaises(ValueError):
            validate(broken)
        bad = {
            'title': 'x',
            'nodes': {'a': {'parents': [], 'duration': True, 'assignee': '', 'capability': ''}},
        }
        with self.assertRaises(ValueError):
            validate(bad)


if __name__ == '__main__':
    unittest.main()
