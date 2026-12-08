# SPDX-License-Identifier: MIT
import copy
import json
import os
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from session_plan import (SCHEMA, check_candidate, unique_model_candidate, validate_record,
                          verification_residuals)


class CoreSessionPlan(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads((ROOT / 'conformance/golden/session-plan-draft-1.json').read_text())
        self.admission = self.fixture['admission']
        self.plan = self.admission['plan']
        direct = self.plan['alternatives'][0]
        self.current = {
            'approved_alternative_id': 'direct', 'request_id': self.plan['request_id'],
            'target': copy.deepcopy(direct['target']), 'route_id': direct['route_id'], 'interaction': None,
            'observation': copy.deepcopy(self.plan['observation']), 'capabilities': self.fixture['capabilities'],
            'session_permissions': ['view'], 'grants': ['view'], 'now': self.fixture['now'],
        }
        self.feedback = self.fixture['feedback']
        self.correlation = {
            'plan': self.plan, 'admitted_alternative_id': 'direct', 'session_id': 'session:01',
            'admitted_at': self.fixture['admitted_at'], 'now': self.fixture['now'],
        }

    def check(self, **facts):
        return check_candidate(self.admission, **(self.current | facts))

    def verify(self, **facts):
        return verification_residuals(self.feedback, **(self.correlation | facts))

    def assert_reasons(self, residuals, *expected):
        self.assertEqual([(r['requirement'], r['reason']) for r in residuals], list(expected))
        for item in residuals:
            validate_record(item, 'residual')

    def test_plan_shape_and_cross_field_rejections(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual(self.check(), [])
        self.plan['required_grants'] = ['view', 'view']  # Rust PermissionSet semantics
        self.assertEqual(self.check(), [])
        for key, changed in [('version', 'unknown'), ('observation', self.plan['observation'] | {'revision': None}),
                             ('valid_from', '2026-02-30T04:00:00Z'), ('require_grants', ['view'])]:
            with self.subTest(key=key), self.assertRaises(ValidationError):
                validate_record(self.plan | {key: changed})
        self.plan['requirements'].append({'id': 'picture', 'capability': 'another'})
        with self.assertRaisesRegex(ValueError, 'Duplicate requirement'):
            self.check()
        self.plan['requirements'].pop()
        self.plan['alternatives'][1]['target']['scope'] = 'fixture:other'
        with self.assertRaisesRegex(ValueError, 'out of scope'):
            self.check()

    def test_freshness_revision_and_validity(self):
        self.assertEqual(self.check(now='2026-12-08T05:01:00+01:00'), [])
        self.assert_reasons(self.check(now='2026-12-08T04:01:00.000000001Z'), ('plan', 'Observation is stale.'))
        self.assert_reasons(self.check(now=self.plan['expires_at']),
                            ('plan', 'Plan is outside its validity period.'), ('plan', 'Observation is stale.'))
        for changes, expected in [({'status': 'partial'}, 'Observation is partial.'),
                                  ({'status': 'unavailable'}, 'Observation is unavailable.'),
                                  ({'observed_at': '2026-12-08T04:00:31Z'}, 'Observation is dated in the future.'),
                                  ({'revision': 'new'}, 'Observation source or revision changed.'),
                                  ({'source': 'another-observer'}, 'Observation source or revision changed.'),
                                  ({'source': ' '}, 'Missing evidence from the required scope and source.'),
                                  ({'scope': 'other'}, 'Missing evidence from the required scope and source.')]:
            with self.subTest(changes=changes):
                self.assert_reasons(self.check(observation=self.current['observation'] | changes), ('plan', expected))

    def test_authority_and_provider_constraints(self):
        self.assert_reasons(self.check(grants=['view', 'control'], session_permissions=['view', 'control']),
                            ('session_permissions', 'Session request does not match the approved permissions.'),
                            ('control', 'Target-local grant exceeds the approved permissions.'))
        self.assert_reasons(self.check(grants=[]), ('view', 'Target-local policy has not granted this permission.'))
        self.admission['expected_input_owner'] = 'session:prior'
        with self.assertRaises(ValidationError):
            self.check()
        direct = self.plan['alternatives'][0]
        endpoint = {'resource': direct['target'], 'endpoint_id': 'keyboard:01'}
        direct['interaction'] = endpoint
        self.plan['alternatives'].pop()
        self.plan['required_grants'].append('control')
        self.plan['requirements'].append({'id': 'keyboard', 'capability': 'input.keyboard'})
        picture = self.current['capabilities'][0]
        keyboard = picture | {'capability': 'input.keyboard',
                              'finding': {'status': 'unsupported', 'provider_id': 'keyboard:01'}}
        self.assert_reasons(self.check(interaction=endpoint, session_permissions=['view', 'control'],
                                       capabilities=[picture, keyboard]),
                            ('control', 'Target-local policy has not granted this permission.'),
                            ('keyboard', 'Bound provider does not support the required capability.'))
        keyboard['finding']['status'] = 'executable'
        facts = {'interaction': endpoint, 'session_permissions': ['view', 'control'], 'grants': ['control', 'view']}
        self.assertEqual(self.check(capabilities=[picture, keyboard], **facts), [])
        self.assert_reasons(self.check(capabilities=[picture, keyboard, keyboard], **facts),
                            ('keyboard', 'Missing or conflicting provider evidence for this capability.'))
        keyboard['finding']['provider_id'] = ' '
        self.assert_reasons(self.check(capabilities=[picture, keyboard], **facts),
                            ('keyboard', 'Missing bound provider identity.'))

    def test_fallback_requires_explicit_approval_and_its_own_observations(self):
        fallback = self.plan['alternatives'][1]
        facts = {'target': fallback['target'], 'route_id': fallback['route_id']}
        self.assert_reasons(self.check(**facts), ('plan', 'Target, route, or interaction binding changed.'))
        self.admission['alternative_id'] = 'fallback'
        self.assert_reasons(self.check(**facts), ('plan', 'Alternative was not approved.'))
        self.assertEqual(self.check(approved_alternative_id='fallback', **facts), [])
        self.assert_reasons(self.check(approved_alternative_id='fallback', capabilities=[], **facts),
                            ('picture', 'Missing or conflicting provider evidence for this capability.'))
        self.admission['alternative_id'] = 'unlisted'
        with self.assertRaisesRegex(ValueError, 'Alternative was not in the plan'):
            self.check(approved_alternative_id='unlisted')

    def test_feedback_correlates_probes_not_receipts_or_lifecycle(self):
        self.assertEqual(self.verify(), [])
        self.assertEqual(self.verify(now='2026-12-08T04:00:55Z'), [])
        self.assert_reasons(self.verify(now='2026-12-08T04:00:55.000000001Z'), ('picture', 'Observation is stale.'))
        self.assert_reasons(self.verify(admitted_at='2026-12-08T04:00:25.000000001Z'),
                            ('picture', 'Effect evidence predates admission.'))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.verify(admitted_alternative_id='fallback')
        self.feedback['policy_receipt'] = {'requested': {}, 'effective': {}, 'limiting': [], 'residual': [],
                                           'policy_version': 'fixture', 'input_hash': '0000000000000000'}
        self.feedback['outcomes'][0]['outcome'] = {'status': 'acknowledged'}
        self.assert_reasons(self.verify(), ('picture', 'Command acknowledged without effect evidence.'))
        self.feedback['outcomes'] = []
        self.assert_reasons(self.verify(), ('picture', 'Missing effect evidence.'))

    def test_model_is_separate_from_provider_and_port_identity(self):
        target = self.current['target']
        model = {'resource': target, 'evidence': self.current['observation'], 'candidates': ['model:x', 'model:y']}
        match, problems = unique_model_candidate(model, now=self.fixture['now'])
        self.assertIsNone(match)
        self.assert_reasons(problems, ('model_identity', 'Model match is missing or ambiguous.'))
        model['candidates'] = ['model:x']
        self.assertEqual(unique_model_candidate(model, now=self.fixture['now']), ('model:x', []))
        self.assert_reasons(self.check(capabilities=[]), ('picture', 'Missing or conflicting provider evidence for this capability.'))
        connector = {'resource': target, 'connector_id': 'hdmi:1'}
        for direction in ['source', 'sink']:
            validate_record({'connector': connector, 'port_id': f'media:{direction}', 'direction': direction},
                            'directional_port')


@unittest.skipUnless(os.environ.get('OZMA_RUNTIME_ROOT'), 'set OZMA_RUNTIME_ROOT to verify runtime mappings')
class RuntimePlanMapping(unittest.TestCase):
    def test_rust_fixture(self):
        runtime = Path(os.environ['OZMA_RUNTIME_ROOT'])
        fixture = json.loads((runtime / 'tests/fixtures/core-plan/c1.json').read_text())
        plan = fixture['preview_plan']
        alternative = plan['alternatives'][0]
        admission = {'plan': plan, 'alternative_id': alternative['id']}
        kwargs = {'approved_alternative_id': alternative['id'], 'request_id': plan['request_id'],
                  'target': alternative['target'], 'route_id': alternative['route_id'], 'interaction': None,
                  'capabilities': fixture['capabilities'], 'session_permissions': ['view'], 'grants': ['view'],
                  'now': fixture['now']}
        self.assertEqual(check_candidate(admission, observation=plan['observation'], **kwargs), [])
        for name in ['partial', 'stale']:
            self.assertEqual(check_candidate(admission, observation=fixture[f'{name}_observation'], **kwargs),
                             [fixture['expected'][name]])
        plan = fixture['control_plan']
        alternative = plan['alternatives'][0]
        control = kwargs | {'request_id': plan['request_id'], 'interaction': alternative['interaction'],
                            'session_permissions': ['view', 'control'], 'observation': plan['observation']}
        self.assertEqual(check_candidate({'plan': plan, 'alternative_id': alternative['id']}, **control),
                         [fixture['expected']['missing_control'], fixture['expected']['unsupported']])
        for feedback, expected in zip(fixture['feedback'], [[fixture['expected']['acknowledged']], []]):
            self.assertEqual(verification_residuals(feedback, plan=fixture['preview_plan'],
                             admitted_alternative_id='selected', session_id='session:preview',
                             admitted_at=fixture['admitted_at'], now=fixture['now']), expected)
        for port in fixture['ports']:
            validate_record(port, 'directional_port')
        self.assertEqual(unique_model_candidate(fixture['model'], now=fixture['now']),
                         (None, [fixture['expected']['ambiguous_model']]))

    def test_python_setup_output(self):
        sys.path.insert(0, os.environ['OZMA_RUNTIME_ROOT'])
        from controller.setup_sessions import ALTERNATIVE, SetupPlan

        target = {'scope': 'controller-native', 'resource_id': 'node:desk'}
        observation = {'scope': target['scope'], 'source': 'node-native-session', 'revision': 'runtime:1',
                       'status': 'complete', 'observed_at': '2026-12-08T04:00:00+00:00', 'max_age_seconds': 120}
        binding = {'observation': observation, 'target': target, 'route_id': 'native-quic:x11', 'capture_id': 'x11',
                   'interaction': {'resource': target, 'endpoint_id': 'native-input'}, 'browser': False}
        for control in [False, True]:
            choices = {'control': control, 'quality': {'max_fps': 24, 'max_bitrate_kbps': 2000}, 'ttl_seconds': 90}
            candidate = SetupPlan.from_binding('principal', 'client', target['resource_id'], 'http://node', binding, choices)
            alternative, = candidate.plan['alternatives']
            providers = {'picture': binding['capture_id'], 'input': binding['interaction']['endpoint_id']}
            capabilities = [{'target': target, 'capability': req['capability'], 'evidence': observation,
                             'finding': {'status': 'executable', 'provider_id': providers[req['capability']]}}
                            for req in candidate.plan['requirements']]
            self.assertEqual(candidate.spec['input']['keyboard'], control)
            self.assertEqual(candidate.spec['privacy']['consent'], 'always')
            permissions = ['view', 'control'] if control else ['view']
            self.assertEqual(check_candidate({'plan': candidate.plan, 'alternative_id': ALTERNATIVE},
                             approved_alternative_id=ALTERNATIVE, request_id=candidate.plan['plan_id'], target=target,
                             route_id=binding['route_id'], interaction=alternative['interaction'], observation=observation,
                             capabilities=capabilities, session_permissions=permissions, grants=permissions,
                             now='2026-12-08T04:00:30Z'), [])
