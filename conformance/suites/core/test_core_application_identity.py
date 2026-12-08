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
from application_identity import (GRAPH_SCHEMA, IDENTITY_SCHEMA, binding_key, check_binding_registration,
                                  project_controller_graph, validate_identity)


def sample_graph(legacy, binding):
    app, window = legacy['nodes']
    instance = binding['window']['instance']
    suffix = instance['instance_id']
    app = app | {'id': f'instance:{suffix}', 'instance': instance}
    window = window | {'id': f'window:{suffix}', 'parent_id': app['id'], 'window': binding['window'],
                       'presentation_binding': binding, 'display_id': binding['display_id']}
    return legacy | {'nodes': [app, window]}


class ApplicationIdentity(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads((ROOT / 'conformance/golden/application-identity-draft-1.json').read_text())
        self.first, self.second, self.replacement = self.fixture['bindings']
        self.legacy = self.fixture['legacy_graph']

    def test_legacy_and_live_graphs(self):
        Draft202012Validator.check_schema(IDENTITY_SCHEMA)
        self.assertEqual(project_controller_graph(self.legacy), (self.legacy, None))
        first = sample_graph(self.legacy, self.first)
        second = sample_graph(self.legacy, self.second)
        both = first | {'nodes': first['nodes'] + second['nodes']}
        with self.assertRaises(ValidationError):
            Draft202012Validator(GRAPH_SCHEMA).validate(both)
        graph, identity = project_controller_graph(both)
        self.assertEqual(len(graph['nodes']), 4)
        windows = [row['window'] for row in identity['nodes'] if 'window' in row]
        self.assertEqual([row['window_id'] for row in windows], ['main', 'main'])
        self.assertNotEqual(*windows)
        self.assertEqual([row['presentation_binding'] for row in identity['nodes'] if 'window' in row],
                         [self.first, self.second])

    def test_stale_companion_and_wrong_node_joins(self):
        graph, identity = project_controller_graph(sample_graph(self.legacy, self.first))
        with self.assertRaisesRegex(ValueError, 'different graph revision'):
            validate_identity(graph | {'revision': graph['revision'] + 1}, identity)
        with self.assertRaisesRegex(ValueError, 'graph window and display'):
            validate_identity(graph, identity | {'nodes': [identity['nodes'][0], identity['nodes'][1] | {
                'presentation_binding': self.replacement}]})
        with self.assertRaisesRegex(ValueError, 'graph node or parent'):
            validate_identity(graph, identity | {'nodes': [identity['nodes'][0] | {
                'instance': self.second['window']['instance']}, identity['nodes'][1]]})
        identity['nodes'][1]['node_id'] = identity['nodes'][0]['node_id']
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            validate_identity(graph, identity)

    def test_rebind_and_retry_preserve_window_identity(self):
        before, old_identity = project_controller_graph(sample_graph(self.legacy, self.first))
        after, new_identity = project_controller_graph(sample_graph(self.legacy, self.replacement))
        self.assertEqual(old_identity['nodes'][1]['window'], new_identity['nodes'][1]['window'])
        self.assertEqual(before['nodes'][1]['id'], after['nodes'][1]['id'])
        self.assertNotEqual(before['nodes'][1]['display_id'], after['nodes'][1]['display_id'])
        active = {binding_key(self.first): self.first}
        check_binding_registration(self.first, current=active, retired_keys=set())
        check_binding_registration(self.second, current=active, retired_keys=set())
        with self.assertRaisesRegex(ValueError, 'use a new ID'):
            check_binding_registration(self.replacement | {'binding_id': self.first['binding_id']},
                                       current=active, retired_keys=set())
        check_binding_registration(self.replacement, current=active, retired_keys=set())
        with self.assertRaisesRegex(ValueError, 'use a new ID'):
            check_binding_registration(self.first, current={}, retired_keys=set(active))

    def test_prevents_authority_or_malformed_identity_in_a_binding(self):
        for changes in [{'granted_control': True}, {'binding_id': '  '}, {'binding_id': 'tab\tid'},
                        {'binding_id': 'x' * 129}]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                check_binding_registration(self.first | changes, current={}, retired_keys=set())


@unittest.skipUnless(os.environ.get('OZMA_RUNTIME_ROOT'), 'set OZMA_RUNTIME_ROOT to verify runtime mappings')
class RuntimeApplicationIdentityMapping(unittest.TestCase):
    def test_controller_projection(self):
        sys.path.insert(0, os.environ['OZMA_RUNTIME_ROOT'])
        from controller.app_identity import PresentationBinding
        from controller.native_ui_sets import compile_application_graph

        fixture = json.loads((ROOT / 'conformance/golden/application-identity-draft-1.json').read_text())
        legacy = compile_application_graph(fixture['app'], revision=14, window_targets={'main': 'saved:desk'})
        self.assertEqual(project_controller_graph(legacy), (legacy, None))
        projections = []
        for raw_binding in fixture['bindings']:
            binding = PresentationBinding.model_validate(raw_binding)
            app = copy.deepcopy(fixture['app'])
            source = compile_application_graph(app, revision=14, instance=binding.window.instance, binding=binding)
            graph, identity = project_controller_graph(source)
            self.assertEqual(identity['nodes'][1]['presentation_binding'], raw_binding)
            self.assertEqual(graph['nodes'][1]['display_id'], binding.display_id)
            projections.append(graph['nodes'][1]['id'])
        self.assertNotEqual(projections[0], projections[1])
        self.assertEqual(projections[0], projections[2])
