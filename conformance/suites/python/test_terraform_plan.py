# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.terraform_plan import summarize


class TerraformPlanTests(unittest.TestCase):
    def test_summarizes_actions_without_copying_other_fields(self):
        plan = {
            'format_version': '1.0',
            'planned_values': {'secret': 'hidden'},
            'resource_changes': [
                {
                    'address': 'x.a',
                    'provider_name': 'secret',
                    'change': {'actions': ['no-op'], 'after': {'secret': 1}},
                },
                {'address': 'x.b', 'change': {'actions': ['read']}},
                {'address': 'x.c', 'change': {'actions': ['create']}},
                {'address': 'x.d', 'change': {'actions': ['update']}},
                {'address': 'x.e', 'change': {'actions': ['delete']}},
                {'address': 'x.f', 'change': {'actions': ['delete', 'create']}},
            ],
        }
        self.assertEqual(
            summarize(plan),
            {
                'resources': {
                    'x.a': ['no-op'],
                    'x.b': ['read'],
                    'x.c': ['create'],
                    'x.d': ['update'],
                    'x.e': ['delete'],
                    'x.f': ['delete', 'create'],
                },
                'destructive': ['x.e', 'x.f'],
            },
        )

    def test_fails_closed(self):
        base = {'format_version': '1.0', 'resource_changes': []}
        cases = [
            {'format_version': '2.0', 'resource_changes': []},
            {**base, 'errored': True},
            {**base, 'complete': False},
            {**base, 'deferred_changes': [{'x': 1}]},
            {**base, 'resource_changes': [{'address': 'x.a', 'change': {'actions': ['invoke']}}]},
            {
                **base,
                'resource_changes': [
                    {'address': 'x.a', 'change': {'actions': ['create']}},
                    {'address': 'x.a', 'change': {'actions': ['delete']}},
                ],
            },
        ]
        for plan in cases:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                summarize(plan)


if __name__ == '__main__':
    unittest.main()
