# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_choices import materialize


def node(*parents):
    return {'parents': list(parents), 'duration': 1, 'assignee': 'a', 'capability': 'build'}


class DeltaChoices(unittest.TestCase):
    def setUp(self):
        self.plan = {
            'title': 'plan',
            'nodes': {
                'base': node(),
                'opt': node('base'),
                'x': node('base'),
                'y': node('base'),
            },
        }
        self.rules = {
            'optional': ['opt'],
            'alternatives': [['x', 'y']],
            'excludes': [['opt', 'x']],
            'when': {'opt': 'enabled'},
        }

    def test_materializes_explicit_subset_and_preserves_edges(self):
        result = materialize(self.plan, self.rules, facts={'enabled': True}, selected=['opt', 'y'])
        self.assertEqual(list(result['nodes']), ['base', 'opt', 'y'])
        self.assertEqual(result['nodes']['opt']['parents'], ['base'])
        self.assertEqual(result['nodes']['y']['parents'], ['base'])
        self.assertIsNot(result['nodes'], self.plan['nodes'])

    def test_rejects_malformed_or_conflicting_choices(self):
        for selected in ([], ['x', 'y'], ['opt', 'x'], ['unknown'], ['base', 'x']):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                materialize(self.plan, self.rules, facts={'enabled': True}, selected=selected)
        with self.assertRaises(ValueError):
            materialize(self.plan, self.rules, facts={}, selected=['opt', 'y'])
        with self.assertRaises(ValueError):
            materialize(self.plan, self.rules, facts={'enabled': True}, selected=['opt', 'y', 'x'])
        bad = dict(self.rules, alternatives=[['x', 'x']])
        with self.assertRaises(ValueError):
            materialize(self.plan, bad, facts={}, selected=['y'])


if __name__ == '__main__':
    unittest.main()
