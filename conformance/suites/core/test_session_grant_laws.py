# SPDX-License-Identifier: MIT
"""Offline grant-set laws for the experimental session-plan checker.

An empty residual list means only that this reference check found no modeled
limitation. It does not admit a session, grant permission, or authorize effects.
"""
import copy
import json
from pathlib import Path
import sys
import unittest

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from session_plan import SCHEMA, check_candidate


FIXTURE = json.loads((ROOT / 'conformance/golden/session-plan-draft-1.json').read_text())
PERMISSIONS = SCHEMA['$defs']['permissions']['items']['enum']


def reasons(residuals):
    return [(item['requirement'], item['reason']) for item in residuals]


class SessionGrantLaws(unittest.TestCase):
    def setUp(self):
        self.admission = copy.deepcopy(FIXTURE['admission'])
        plan = self.admission['plan']
        direct = plan['alternatives'][0]
        self.facts = {
            'approved_alternative_id': 'direct',
            'request_id': plan['request_id'],
            'target': copy.deepcopy(direct['target']),
            'route_id': direct['route_id'],
            'interaction': None,
            'observation': copy.deepcopy(plan['observation']),
            'capabilities': copy.deepcopy(FIXTURE['capabilities']),
            'session_permissions': ['view'],
            'grants': ['view'],
            'now': FIXTURE['now'],
        }

    def check(self, *, admission=None, **changes):
        admission = copy.deepcopy(self.admission if admission is None else admission)
        facts = copy.deepcopy(self.facts | changes)
        before_admission, before_facts = copy.deepcopy(admission), copy.deepcopy(facts)
        try:
            return check_candidate(admission, **facts)
        finally:
            self.assertEqual(admission, before_admission)
            self.assertEqual(facts, before_facts)

    def test_requested_permissions_vary_independently_over_every_extra(self):
        for extra in PERMISSIONS:
            if extra == 'view':
                continue
            with self.subTest(extra_requested_permission=extra):
                self.assertEqual(reasons(self.check(session_permissions=['view', extra])), [
                    ('session_permissions', 'Session request does not match the approved permissions.'),
                ])

    def test_target_grants_vary_independently_over_every_extra(self):
        for extra in PERMISSIONS:
            if extra == 'view':
                continue
            with self.subTest(extra_target_grant=extra):
                self.assertEqual(reasons(self.check(grants=['view', extra])), [
                    (extra, 'Target-local grant exceeds the approved permissions.'),
                ])

    def test_missing_and_excess_target_grants_are_reported_together(self):
        self.assertEqual(reasons(self.check(grants=['control'])), [
            ('view', 'Target-local policy has not granted this permission.'),
            ('control', 'Target-local grant exceeds the approved permissions.'),
        ])

    def test_request_mismatch_does_not_hide_missing_or_excess_grants(self):
        result = self.check(session_permissions=['view', 'audio'], grants=['admin', 'control'])
        self.assertEqual(reasons(result), [
            ('session_permissions', 'Session request does not match the approved permissions.'),
            ('view', 'Target-local policy has not granted this permission.'),
            ('control', 'Target-local grant exceeds the approved permissions.'),
            ('admin', 'Target-local grant exceeds the approved permissions.'),
        ])

    def test_reordered_duplicate_arrays_are_checked_with_permission_set_semantics(self):
        admission = copy.deepcopy(self.admission)
        plan = admission['plan']
        plan['required_grants'] = ['control', 'view', 'control']
        for alternative in plan['alternatives']:
            alternative['interaction'] = {
                'resource': copy.deepcopy(alternative['target']),
                'endpoint_id': 'synthetic-input',
            }
        direct = plan['alternatives'][0]
        self.assertEqual(self.check(
            admission=admission,
            interaction=copy.deepcopy(direct['interaction']),
            session_permissions=['view', 'control', 'view'],
            grants=['control', 'view', 'control'],
        ), [])

    def test_unknown_permissions_are_schema_errors_for_requested_and_granted_sets(self):
        for field in ('session_permissions', 'grants'):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.check(**{field: ['view', 'not-a-registered-permission']})

    def test_empty_residuals_are_reference_check_results_not_authority(self):
        self.assertEqual(self.check(), [])
        # check_candidate returns analysis only; it has no session or grant
        # issuer and cannot change target policy or produce an effect.


if __name__ == '__main__':
    unittest.main()
