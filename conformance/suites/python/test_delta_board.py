# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_board import board, gantt


class DeltaBoardTests(unittest.TestCase):
    def setUp(self):
        self.project = {
            'title': 'Plan <Q>',
            'nodes': {
                'a': {'parents': [], 'duration': 2, 'assignee': 'Ada', 'capability': 'build'},
                'b': {'parents': ['a'], 'duration': 0, 'assignee': 'Lin', 'capability': 'review'},
                'c': {'parents': ['a'], 'duration': 3, 'assignee': 'Ada', 'capability': 'test'},
            },
        }
        self.schedule = {
            'order': ['a', 'b', 'c'],
            'ready': ['c'],
            'blocked': ['b'],
            'critical_path': ['a', 'b'],
            'duration': 5,
            'dates': {'a': {'start': 0, 'end': 2}, 'b': {'start': 2, 'end': 2}, 'c': {'start': 2, 'end': 5}},
        }

    def test_board_columns_assignments_and_milestones(self):
        self.assertEqual(
            board(self.project, self.schedule),
            {
                'columns': {'ready': ['c'], 'blocked': ['b'], 'satisfied': ['a']},
                'assignments': {'Ada': ['a', 'c'], 'Lin': ['b']},
                'milestones': ['b'],
            },
        )

    def test_gantt_is_accessible_escaped_and_marks_critical_path(self):
        html = gantt(self.project, self.schedule)
        self.assertIn('aria-label="Gantt schedule for Plan &lt;Q&gt;"', html)
        self.assertIn('Plan &lt;Q&gt;', html)
        self.assertNotIn('Plan <Q>', html)
        self.assertIn('class="task critical"', html)
        self.assertIn('data-duration="0" data-progress="0"', html)
        self.assertIn('start 2; end 2; duration 0; progress 0 percent', html)
        self.assertIn('<style>', html)


if __name__ == '__main__':
    unittest.main()
