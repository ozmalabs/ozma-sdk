# SPDX-License-Identifier: MIT
"""Offline temporal laws for session-plan effect verification.

Normative prose requires effect evidence at or after admission and still fresh
in target scope. These tests record the reference model's boundary behavior;
they do not authenticate an observer, verify a live session, or establish
runtime effects. The comparisons below show the model's exact equality cases.
"""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from session_plan import verification_residuals


FIXTURE = json.loads((ROOT / 'conformance/golden/session-plan-draft-1.json').read_text())


def evidence(observed_at, *, max_age_seconds=30, scope='fixture:desk', source='fixture:render'):
    return {
        'source': source,
        'scope': scope,
        'status': 'complete',
        'observed_at': observed_at,
        'max_age_seconds': max_age_seconds,
        'revision': None,
    }


def feedback_for(observed_at):
    feedback = copy.deepcopy(FIXTURE['feedback'])
    feedback['outcomes'][0]['outcome'] = {
        'status': 'verified', 'evidence': evidence(observed_at),
    }
    return feedback


def residual_pairs(items):
    return [(item['requirement'], item['reason']) for item in items]


class SessionTemporalLaws(unittest.TestCase):
    def verify(self, feedback, *, admitted_at=FIXTURE['admitted_at'], now=FIXTURE['now'], plan=None):
        return verification_residuals(
            feedback,
            plan=copy.deepcopy(FIXTURE['admission']['plan']) if plan is None else plan,
            admitted_alternative_id='direct',
            session_id='session:01',
            admitted_at=admitted_at,
            now=now,
        )

    def test_effect_observation_relative_to_admission_by_one_nanosecond(self):
        # The implementation rejects strictly earlier evidence. Equality is
        # accepted, consistent with the prose's “at or after admission” rule.
        cases = [
            ('2026-12-08T04:00:24.999999999Z', [('picture', 'Effect evidence predates admission.')]),
            ('2026-12-08T04:00:25Z', []),
            ('2026-12-08T04:00:25.000000001Z', []),
        ]
        for observed_at, expected in cases:
            feedback = feedback_for(observed_at)
            original_feedback = copy.deepcopy(feedback)
            original_plan = copy.deepcopy(FIXTURE['admission']['plan'])
            with self.subTest(observed_at=observed_at):
                self.assertEqual(residual_pairs(self.verify(feedback)), expected)
                self.assertEqual(feedback, original_feedback)
                self.assertEqual(FIXTURE['admission']['plan'], original_plan)

    def test_effect_observation_relative_to_now_by_one_nanosecond(self):
        now = '2026-12-08T04:00:30Z'
        cases = [
            ('2026-12-08T04:00:29.999999999Z', []),
            ('2026-12-08T04:00:30Z', []),
            ('2026-12-08T04:00:30.000000001Z', [('picture', 'Observation is dated in the future.')]),
        ]
        for observed_at, expected in cases:
            feedback = feedback_for(observed_at)
            before = copy.deepcopy(feedback)
            with self.subTest(observed_at=observed_at):
                self.assertEqual(residual_pairs(self.verify(feedback, now=now)), expected)
                self.assertEqual(feedback, before)

    def test_effect_age_against_maximum_age_by_one_nanosecond(self):
        observed_at = '2026-12-08T04:00:00Z'
        admitted_at = '2026-12-07T23:59:00Z'
        cases = [
            ('2026-12-08T04:00:29.999999999Z', []),
            ('2026-12-08T04:00:30Z', []),
            ('2026-12-08T04:00:30.000000001Z', [('picture', 'Observation is stale.')]),
        ]
        for now, expected in cases:
            feedback = feedback_for(observed_at)
            before = copy.deepcopy(feedback)
            with self.subTest(now=now):
                self.assertEqual(residual_pairs(self.verify(feedback, admitted_at=admitted_at, now=now)), expected)
                self.assertEqual(feedback, before)

    def test_stale_and_missing_correlated_effects_remain_residual_with_fresh_effect(self):
        plan = copy.deepcopy(FIXTURE['admission']['plan'])
        plan['requirements'].extend([
            {'id': 'input', 'capability': 'input.control'},
            {'id': 'audio', 'capability': 'audio.playback'},
        ])
        feedback = copy.deepcopy(FIXTURE['feedback'])
        feedback['outcomes'][0]['outcome'] = {
            'status': 'verified',
            'evidence': evidence('2026-12-08T04:00:25Z'),
        }
        feedback['outcomes'].append({
            'requirement': 'input',
            'outcome': {'status': 'verified', 'evidence': evidence('2026-12-08T04:00:55Z')},
        })
        # audio has no outcome: no evidence is visible for this requirement.
        now = '2026-12-08T04:00:55.000000001Z'
        before_feedback, before_plan = copy.deepcopy(feedback), copy.deepcopy(plan)
        self.assertEqual(residual_pairs(self.verify(feedback, now=now, plan=plan)), [
            ('picture', 'Observation is stale.'),
            ('audio', 'Missing effect evidence.'),
        ])
        self.assertEqual(feedback, before_feedback)
        self.assertEqual(plan, before_plan)


if __name__ == '__main__':
    unittest.main()
