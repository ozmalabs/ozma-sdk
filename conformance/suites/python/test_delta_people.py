# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_people import candidates, eligible, validate_team


class PeopleTests(unittest.TestCase):
    def setUp(self):
        self.team = {
            'version': 1,
            'members': {
                'zoe': {'capabilities': ['review', 'write'], 'active': True},
                'amy': {'capabilities': ['review'], 'active': True},
                'off': {'capabilities': ['review'], 'active': False},
            },
            'pools': {'approvers': ['zoe', 'amy']},
        }

    def test_validate_returns_team_and_resolution(self):
        self.assertIs(validate_team(self.team), self.team)
        self.assertTrue(eligible(self.team, 'zoe', 'write'))
        self.assertFalse(eligible(self.team, 'off', 'review'))
        self.assertTrue(eligible(self.team, 'zoe', 'write', pool='approvers'))
        self.assertFalse(eligible(self.team, 'zoe', 'write', pool='missing'))
        self.assertEqual(candidates(self.team, 'review'), ['amy', 'zoe'])
        self.assertEqual(candidates(self.team, 'review', 'approvers'), ['amy', 'zoe'])
        self.assertEqual(candidates(self.team, 'review', 'missing'), [])

    def test_invalid_shapes_and_duplicates(self):
        for mutate in (
            lambda t: t.update(version=True),
            lambda t: t['members']['zoe']['capabilities'].append('write'),
            lambda t: t['pools']['approvers'].append('amy'),
            lambda t: t['pools']['approvers'].append('unknown'),
            lambda t: t['members'].update({' ': {'capabilities': [], 'active': True}}),
        ):
            import copy

            team = copy.deepcopy(self.team)
            mutate(team)
            with self.subTest(team=team), self.assertRaises(ValueError):
                validate_team(team)
