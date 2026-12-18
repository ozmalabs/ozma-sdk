# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_graph as graph


class SDKGraph(unittest.TestCase):
    def test_offline_determinism_and_impact(self):
        self.assertEqual(self.snapshot, graph.build())
        impacted = graph.impact(self.snapshot, 'org.ozma.service-contract/1')
        self.assertIn('invariant:interface.application', impacted)
        view = graph.explain(self.snapshot, 'org.ozma.interface-intent/1')
        self.assertIn('invariant:interface.application', view['invariants'])
        self.assertTrue(any(e['kind'] == 'check_source' for e in view['relationships']))
        self.assertIn('ozagia-console-web/draft-1', impacted)
        self.assertNotIn('invariant:resource.lease', impacted)
        self.assertIn('spec/schemas/core/crypto-policy-v1.schema.json', graph.impact(
            self.snapshot, 'https://ozma.dev/schemas/core/crypto-suite-v1.schema.json'))
        self.assertEqual(self.snapshot['nodes']['org.ozma.display/1']['kind'], 'marker')
        with self.assertRaisesRegex(ValueError, 'unknown node'):
            graph.impact(self.snapshot, 'display')

    def test_public_graph_operations_validate_v1_envelope(self):
        # These valid calls also guard the public result shapes against accidental changes.
        self.assertEqual(graph.explain(self.snapshot, 'org.ozma.interface-intent/1')['subject'],
                         'org.ozma.interface-intent/1')
        self.assertIn('org.ozma.service-contract/1', graph.impact(
            self.snapshot, 'org.ozma.service-contract/1'))
        projection = graph.Apertures(self.snapshot).view('org.ozma.interface-intent/1', 'orient')
        self.assertEqual(projection['subject'], 'org.ozma.interface-intent/1')

        malformed = []
        for key in ('version', 'sources', 'nodes', 'edges'):
            graph_value = dict(self.snapshot)
            del graph_value[key]
            malformed.append((f'missing {key}', graph_value, 'exact version/sources/nodes/edges keys'))
        graph_value = dict(self.snapshot, unexpected=True)
        malformed.append(('extra key', graph_value, 'exact version/sources/nodes/edges keys'))
        for version in (True, 1.0, 2):
            malformed.append((f'version {version!r}', dict(self.snapshot, version=version),
                              'version must be integer 1'))
        for field, value in [('sources', []), ('nodes', []), ('edges', {})]:
            malformed.append((f'{field} type', dict(self.snapshot, **{field: value}),
                              f'{field} must be'))

        operations = (
            lambda value: graph.explain(value, 'org.ozma.interface-intent/1'),
            lambda value: graph.impact(value, 'org.ozma.interface-intent/1'),
            graph.Apertures,
        )
        for name, graph_value, message in malformed:
            for operation in operations:
                with self.subTest(case=name, operation=operation), self.assertRaisesRegex(
                        ValueError, message):
                    operation(graph_value)

    def test_full_graph_validation_and_build_output(self):
        self.assertIsNone(graph.validate_graph(self.snapshot))
        self.assertEqual(graph.build(), self.snapshot)

        mutations = []

        value = copy.deepcopy(self.snapshot)
        value['sources']['../escape'] = '0' * 64
        mutations.append(('unsafe source name', value, 'unsafe source name'))

        value = copy.deepcopy(self.snapshot)
        value['sources'][next(iter(value['sources']))] = 'not-a-digest'
        mutations.append(('malformed source digest', value, 'source digest'))

        value = copy.deepcopy(self.snapshot)
        value['nodes']['bad-node'] = None
        mutations.append(('non-object node', value, 'node must be an object'))

        value = copy.deepcopy(self.snapshot)
        value['nodes']['bad-node'] = {'kind': 'unknown'}
        mutations.append(('unknown node kind', value, 'recognized kind'))

        for label, alter, message in [
                ('edge extra member', lambda edge: edge.update(extra=True), 'exact source/kind'),
                ('edge malformed field', lambda edge: edge.update(detail=1), 'edge fields must be strings'),
                ('unknown edge kind', lambda edge: edge.update(kind='unknown'), 'unknown edge kind'),
                ('dangling edge', lambda edge: edge.update(target='missing-node'), 'dangling edge')]:
            value = copy.deepcopy(self.snapshot)
            alter(value['edges'][0])
            mutations.append((label, value, message))

        value = copy.deepcopy(self.snapshot)
        value['edges'].append(copy.deepcopy(value['edges'][0]))
        mutations.append(('duplicate edge', value, 'duplicate edge'))

        for label, value, message in mutations:
            with self.subTest(case=label), self.assertRaisesRegex(ValueError, message):
                graph.validate_graph(value)

    @staticmethod
    def _assert_reviewed_coverage(snapshot, expected):
        rules = expected['rules']
        expected_by_id = {rule['id']: rule for rule in rules}
        if len(expected_by_id) != len(rules):
            raise AssertionError('coverage fixture contains duplicate invariant IDs')
        invariant_ids = {
            key.removeprefix('invariant:')
            for key, node in snapshot['nodes'].items()
            if node.get('kind') == 'invariant'
        }
        if invariant_ids != set(expected_by_id):
            raise AssertionError(f'invariant IDs differ: {invariant_ids} != {set(expected_by_id)}')
        aliases = expected['aliases']
        expected_aliases = {alias['id']: alias['path'] for alias in aliases}
        if len(expected_aliases) != len(aliases):
            raise AssertionError('coverage fixture contains ambiguous alias IDs')
        alias_ids = {key for key, node in snapshot['nodes'].items() if node.get('kind') == 'alias'}
        if alias_ids != set(expected_aliases):
            raise AssertionError('schema alias IDs differ')
        alias_paths = {
            (edge['source'], edge['target']) for edge in snapshot['edges']
            if edge['kind'] == 'defined_by' and edge['source'] in alias_ids
        }
        if alias_paths != set(expected_aliases.items()):
            raise AssertionError('schema alias paths or defined_by edges differ')
        for rule_id, rule in expected_by_id.items():
            key = 'invariant:' + rule_id
            node = snapshot['nodes'][key]
            if node.get('pointer') != rule['pointer']:
                raise AssertionError(f'{key} pointer differs')
            constrains = [edge for edge in snapshot['edges']
                          if edge['source'] == key and edge['kind'] == 'constrains']
            if {(edge['target'], edge['detail']) for edge in constrains} != {
                    (rule['subject'], rule['pointer'])}:
                raise AssertionError(f'{key} subject or constrains pointer differs')
        dependencies = sorted((edge['source'], edge['target'], edge['detail'])
                              for edge in snapshot['edges'] if edge['kind'] == 'depends_on')
        reviewed = sorted((rule['subject'], target, 'invariant:' + rule['id'])
                          for rule in rules for target in rule['dependencies'])
        if dependencies != reviewed:
            raise AssertionError('semantic dependencies differ')

    @classmethod
    def setUpClass(cls):
        cls.snapshot = graph.build()
        cls.coverage = json.loads(
            (ROOT / 'conformance/golden/sdk-graph-coverage-v1.json').read_text(),
            object_pairs_hook=graph.unique)
        if cls.coverage.get('format') != 'org.ozma.sdk-graph-coverage/1':
            raise AssertionError('unsupported reviewed graph coverage fixture')

    def test_reviewed_graph_coverage_matches_built_graph(self):
        self._assert_reviewed_coverage(self.snapshot, self.coverage)

    def test_reviewed_graph_coverage_rejects_drift(self):
        cases = []
        removed = copy.deepcopy(self.snapshot)
        del removed['nodes']['invariant:resource.event']
        cases.append(('removed invariant', removed))

        added = copy.deepcopy(self.snapshot)
        added['nodes']['invariant:unexpected'] = {'kind': 'invariant'}
        cases.append(('added invariant', added))

        retargeted_subject = copy.deepcopy(self.snapshot)
        for edge in retargeted_subject['edges']:
            if edge['source'] == 'invariant:interface.application' and edge['kind'] == 'constrains':
                edge['target'] = 'org.ozma.application/1'
        cases.append(('retargeted subject', retargeted_subject))

        retargeted_pointer = copy.deepcopy(self.snapshot)
        retargeted_pointer['nodes']['invariant:interface.application']['pointer'] = '/$defs/control'
        cases.append(('retargeted pointer', retargeted_pointer))

        lost_dependency = copy.deepcopy(self.snapshot)
        lost_dependency['edges'] = [edge for edge in lost_dependency['edges'] if not (
            edge['source'] == 'org.ozma.application/1' and edge['kind'] == 'depends_on'
            and edge['target'] == 'org.ozma.service-contract/1'
            and edge['detail'] == 'invariant:application.task')]
        cases.append(('lost dependency', lost_dependency))

        extra = copy.deepcopy(self.snapshot)
        extra['edges'].append(dict(source='org.ozma.resource-lease/1', kind='depends_on',
                                   target='org.ozma.application/1', detail='invariant:application.task'))
        cases.append(('unreviewed dependency source', extra))

        lost_alias = copy.deepcopy(self.snapshot)
        lost_alias_id = self.coverage['aliases'][0]['id']
        del lost_alias['nodes'][lost_alias_id]
        lost_alias['edges'] = [edge for edge in lost_alias['edges'] if edge['source'] != lost_alias_id]
        cases.append(('lost alias', lost_alias))

        added_alias = copy.deepcopy(self.snapshot)
        added_alias_id = 'https://example.invalid/unreviewed.schema.json'
        added_alias['nodes'][added_alias_id] = {'kind': 'alias'}
        added_alias['edges'].append(dict(source=added_alias_id, kind='defined_by',
                                         target='spec/schemas/core/resource-lease-v1.schema.json', detail=''))
        cases.append(('added alias', added_alias))

        retargeted_alias = copy.deepcopy(self.snapshot)
        alias_id = self.coverage['aliases'][0]['id']
        for edge in retargeted_alias['edges']:
            if edge['source'] == alias_id and edge['kind'] == 'defined_by':
                edge['target'] = 'spec/contracts/inference/result.schema.json'
        cases.append(('retargeted alias', retargeted_alias))

        missing_alias_edge = copy.deepcopy(self.snapshot)
        alias_id = self.coverage['aliases'][0]['id']
        missing_alias_edge['edges'] = [edge for edge in missing_alias_edge['edges'] if not (
            edge['source'] == alias_id and edge['kind'] == 'defined_by')]
        cases.append(('missing alias defined_by edge', missing_alias_edge))

        for name, snapshot in cases:
            with self.subTest(name=name), self.assertRaises(AssertionError):
                self._assert_reviewed_coverage(snapshot, self.coverage)

    def test_registry_rejects_ambiguous_schema_alias_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in self.snapshot['sources']:
                target = root / name
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, target)
            first, second = self.coverage['aliases'][:2]
            first_path = root / first['path']
            second_path = root / second['path']
            second_schema = json.loads(second_path.read_text())
            first_schema = json.loads(first_path.read_text())
            second_schema['$id'] = first_schema['$id']
            second_path.write_text(json.dumps(second_schema))
            with self.assertRaisesRegex(ValueError, 'ambiguous identifier'):
                graph.load_registry(root / 'spec')

    def test_observation_and_event_are_not_interchangeable(self):
        schema = json.loads((ROOT / 'spec/schemas/core/resource-lease-v1.schema.json').read_text(),
                            object_pairs_hook=graph.unique)
        observation = dict(resource='memoryBytes', strength='hard', source='fixture', observedAtMs=1)
        event = dict(observation, kind='enforcement', leaseId='lease-A')
        for path, valid, invalid in [('$defs/lease/properties/enforcement/items', observation, event),
                                     ('properties/events/items', event, observation)]:
            validator = Draft202012Validator({'$defs': schema['$defs'], **graph.pointer(schema, '/' + path)})
            validator.validate(valid)
            self.assertFalse(validator.is_valid(invalid))

    def test_reject_structural_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in self.snapshot['sources']:
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, root / name)
            lease = root / 'spec/schemas/core/resource-lease-v1.schema.json'
            original = lease.read_text()
            for before, after, reason in [
                ('"$defs":', '"$defs": {}, "$defs":', 'duplicate JSON key'),
                ('#/$defs/positive', '#/$defs/absent', 'unresolved pointer'),
                ('#/$defs/positive', 'https://invalid.example/schema', 'unknown schema ref'),
                ('"fencingToken",', '', 'required fields changed'),
                ('"#/$defs/lease"', '"#/$defs/claim"', 'record binding changed'),
                ('"leaseEpoch": {"$ref": "#/$defs/positive"}',
                 '"leaseEpoch": {"$ref": "#/$defs/time"}', 'leaseEpoch'),
            ]:
                with self.subTest(reason=reason):
                    self.assertIn(before, original)
                    lease.write_text(original.replace(before, after))
                    with self.assertRaisesRegex(ValueError, reason):
                        graph.build(root)
            lease.write_text(original)
            (root / 'spec/schemas/stray.schema.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'unregistered schema'):
                graph.build(root)

    def test_each_initial_rule_rejects_loss_of_a_required_field(self):
        rules = json.loads((ROOT / 'spec/meta/invariants.json').read_text())['rules']
        self.assertEqual({rule['id'] for rule in rules}, {
            'application.task', 'interface.application', 'interface.control',
            'resource.lease', 'resource.observation', 'resource.event', 'instruction.acceptance',
        })
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in self.snapshot['sources']:
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, root / name)
            index = graph.load_registry(root / 'spec')
            for rule in rules:
                with self.subTest(rule=rule['id']):
                    path = index[rule['subject']]
                    original = path.read_bytes()
                    schema = json.loads(original, object_pairs_hook=graph.unique)
                    graph.pointer(schema, rule['pointer'])['required'].pop()
                    try:
                        path.write_text(json.dumps(schema))
                        with self.assertRaisesRegex(ValueError, 'invariant:' + rule['id'] + ': closed record'):
                            graph.build(root)
                    finally:
                        path.write_bytes(original)

    def test_invariant_ledger_shape_and_version_are_validated_before_use(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in self.snapshot['sources']:
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, root / name)
            ledger_path = root / 'spec/meta/invariants.json'
            original = json.loads(ledger_path.read_text(), object_pairs_hook=graph.unique)
            self.assertEqual(graph.build(root), self.snapshot)

            invalid_ledgers = [
                ({'rules': original['rules']}, 'exact version/rules keys'),
                ({**original, 'extra': True}, 'exact version/rules keys'),
                ({**original, 'version': True}, 'version must be integer 1'),
                ({**original, 'version': 1.0}, 'version must be integer 1'),
                ({**original, 'version': 2}, 'version must be integer 1'),
                ({**original, 'rules': []}, 'rules must be a nonempty list'),
                ({**original, 'rules': {}}, 'rules must be a nonempty list'),
                ({**original, 'rules': [None]}, 'expected object'),
                ({**original, 'rules': ['rule']}, 'expected object'),
            ]
            for ledger, message in invalid_ledgers:
                with self.subTest(message=message, ledger=ledger):
                    ledger_path.write_text(json.dumps(ledger))
                    with self.assertRaisesRegex(ValueError, message):
                        graph.build(root)

            for field in ('id', 'subject', 'pointer', 'fields', 'depends', 'prose', 'check', 'meaning'):
                with self.subTest(missing_rule_field=field):
                    ledger = json.loads(json.dumps(original))
                    del ledger['rules'][0][field]
                    ledger_path.write_text(json.dumps(ledger))
                    with self.assertRaisesRegex(ValueError, 'missing required fields'):
                        graph.build(root)

            ledger = json.loads(json.dumps(original))
            ledger['rules'][0]['surprise'] = True
            ledger_path.write_text(json.dumps(ledger))
            with self.assertRaisesRegex(ValueError, 'unknown invariant attribute'):
                graph.build(root)

    def test_pointer_and_literal_boundaries(self):
        self.assertEqual(graph.pointer({'a/b': [{'~': 1}]}, '/a~1b/0/~0'), 1)
        self.assertEqual(list(graph.references({'const': {'$ref': 'data'}})), [])
        with self.assertRaisesRegex(ValueError, 'unsupported reference scope'):
            list(graph.references({'properties': {'a': {'$id': 'sub'}}}))

    def test_dynamic_registry_reader_rejects_duplicate_members_at_any_depth(self):
        with tempfile.TemporaryDirectory() as directory:
            spec = Path(directory) / 'spec'
            spec.mkdir()
            registry = spec / 'registry.json'
            registry.write_text(
                '{"schemas":[],"documents":[],"metadata":{"nested":{"entry":1,"entry":2}}}')
            with self.assertRaisesRegex(ValueError, 'duplicate JSON key: entry'):
                graph.load_registry(spec)

            registry.write_text(json.dumps({
                "schemas": [{"id": "urn:declared", "document": "nested.schema.json"}],
                "documents": [],
            }))
            schema = spec / 'nested.schema.json'
            schema.write_text(
                '{"$id":"urn:schema","properties":{"nested":[{"value":1,"value":2}]}}')
            with self.assertRaisesRegex(ValueError, 'duplicate JSON key: value'):
                graph.load_registry(spec)

            schema.write_text(json.dumps({"$id": "urn:schema", "type": "object"}))
            self.assertEqual(graph.load_registry(spec), {
                'urn:declared': schema.resolve(), 'urn:schema': schema.resolve(),
            })

    def test_aperture_refinement(self):
        views = graph.Apertures(self.snapshot)
        service = 'org.ozma.service-contract/1'
        intent = 'org.ozma.interface-intent/1'
        shallow = views.view(service, 'review', 0)
        deep = views.view(service, 'review', 2)
        self.assertEqual(set(shallow['subjects']), {service})
        self.assertEqual(shallow['expand_from'], [service])
        self.assertEqual(deep['subjects'][intent]['distance'], 2)
        self.assertNotIn('org.ozma.resource-lease/1', deep['subjects'])
        self.assertEqual(shallow['snapshot'], deep['snapshot'])
        self.assertIn(service, views.view(intent, 'orient', 2)['subjects'])
        self.assertNotIn(intent, views.view(service, 'orient', 2)['subjects'])
        verify = views.view(service, 'verify', 2)
        self.assertIn('conformance/suites/core/test_application_interaction.py', verify['checks'])
        self.assertEqual(verify['coverage']['check_results'], 'unassessed')

    def test_aperture_focus_and_blind_spots(self):
        views = graph.Apertures(self.snapshot)
        result = views.view('invariant:resource.observation', 'implement')
        rules = result['subjects'][result['subject']]['rules']
        self.assertIsInstance(rules['invariant:resource.event'], str)
        self.assertIn('leaseId', rules['invariant:resource.observation']['absent'])
        uri = 'https://ozma.dev/schemas/core/resource-lease-v1.schema.json'
        self.assertEqual(views.view(uri, 'orient')['subject'], result['subject'])
        marker = views.view('org.ozma.display/1', 'verify')
        self.assertEqual(marker['coverage']['without_declared_rules'], ['org.ozma.display/1'])
        self.assertEqual(marker['coverage']['external_consumers'], 'unknown')
        for args in [('missing', 'review', 0), (uri, 'admin', 1), (uri, 'orient', -1),
                     (uri, 'verify', 9)]:
            with self.assertRaises(ValueError):
                views.view(*args)
