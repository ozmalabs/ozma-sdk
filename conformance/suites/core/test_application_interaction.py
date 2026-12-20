# SPDX-License-Identifier: MIT
import argparse
import json
import os
from pathlib import Path
import sys
import unittest

from jsonschema import Draft7Validator, Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from application_interaction import APP, EVENT, HINTS, WIDGET, Application
from schema_registry import load_registry


class ApplicationInteraction(unittest.TestCase):
    def setUp(self):
        f = json.loads((ROOT / 'conformance/golden/application-interaction.json').read_text())
        self.app, self.services, self.hints, self.trace = (f[k] for k in ('application', 'contracts', 'hints', 'trace'))
        self.model = Application(self.app, self.services, self.hints)

    def test_offline_registry_and_headless_replay(self):
        index = load_registry(ROOT / 'spec')
        for schema in (APP, EVENT, HINTS):
            Draft202012Validator.check_schema(schema)
            self.assertEqual(index[schema['$id']], index[schema['properties']['schema']['const']])
        plain = Application(self.app, self.services)
        self.assertEqual(plain.replay(self.trace), self.model.replay(self.trace))
        self.assertEqual(self.model.replay(self.trace[:-1]), ({'selected': 'desk', 'nodes': ['desk']}, {'4': 'focus.activate'}))
        self.assertEqual(self.model.replay(self.trace)[0]['focus'], 'desk')

    def test_rpc_both_directions(self):
        pending = {}
        for event in self.trace:
            if event['kind'] == 'local':
                with self.assertRaises(ValueError):
                    self.model.rpc(event)
                continue
            frame = self.model.rpc(event)
            self.assertEqual(self.model.from_rpc(frame, pending), event)
            if event['kind'] == 'invoke':
                pending[event['request_id']] = event['task']
            else:
                pending.pop(event['request_id'])
        external = {'jsonrpc': '2.0', 'id': 'client.7', 'method': 'nodes.inspect', 'params': {'node': 'lab'}}
        self.assertEqual(self.model.rpc(self.model.from_rpc(external)), external)
        for extra in ({'params': ['lab']}, {'id': None}, {'result': 'lab'}, {'method': 'unknown'}):
            with self.assertRaises((ValueError, ValidationError)):
                self.model.from_rpc(external | extra)

    def test_service_catalog_and_storage_profile_join(self):
        index = load_registry(ROOT / 'spec')
        for path in (ROOT / 'spec/contracts').glob('*.json'):
            service = json.loads(path.read_text())
            if service.get('schema') == 'org.ozma.service-contract/1':
                self.assertEqual(index[service['id'] + '/' + service['revision']], path)
        service = json.loads(index['storage-open/draft-1'].read_text())
        task = dict(contract=service['id'], revision=service['revision'], operation='open',
                    confirmation=False, permissions=['storage.read'])
        model = Application(self.app | {'tasks': {'open': task}}, [service])
        target = dict(schema='org.ozma.storage-reference/1', authority='mesh', collection='project',
                      item='notes', selection={'kind': 'head'})
        args = dict(requestId='open-1', target=target, mode='follow')
        model.invoke('open', args, 'open-1')
        with self.assertRaises(ValidationError):
            model.invoke('open', args | {'target': target | {'authority': ''}}, 'open-2')
        with self.assertRaisesRegex(ValueError, 'named argument projection'):
            Application(self.app | {'tasks': {'read': task | {'operation': 'read'}}}, [service])

    def test_slot_serialization(self):
        first, failed, second, result = self.trace[5:]
        with self.assertRaisesRegex(ValueError, 'concurrent slot'):
            self.model.replay([first, second, result, result | {'request_id': first['request_id']}])
        self.assertEqual(self.model.replay([first, failed, second, result]), ({'focus': 'desk'}, {}))

        # Reusing an old request ID after a later successful update is stale.
        stale = result | {'request_id': first['request_id'], 'value': 'old'}
        with self.assertRaisesRegex(ValueError, 'unmatched outcome'):
            self.model.replay([first, result, second, result | {'request_id': second['request_id']}, stale])

    def test_replay_independent_slots_can_complete_in_reverse_order(self):
        nodes_invoke = self.trace[0]
        focus_invoke = self.trace[7]
        focus_return = self.trace[8]
        nodes_return = self.trace[1]
        state, pending = self.model.replay(
            [nodes_invoke, focus_invoke, focus_return, nodes_return])
        self.assertEqual(state, {'focus': 'desk', 'nodes': ['desk']})
        self.assertEqual(pending, {})

    def test_replay_rejects_request_id_reuse_after_failure(self):
        invoke, failure = self.trace[5:7]
        with self.assertRaisesRegex(ValueError, 'duplicate invocation'):
            self.model.replay([invoke, failure, invoke, failure])

    def test_all_native_service_revisions_resolve_offline(self):
        index = load_registry(ROOT / 'spec')
        service_paths = sorted((ROOT / 'spec/contracts').glob('*.json'))
        contracts = [json.loads(path.read_text()) for path in service_paths
                     if json.loads(path.read_text()).get('schema') == 'org.ozma.service-contract/1']
        self.assertEqual(len(contracts), 8)
        self.assertIn(('code-graph', 'draft-1'), {(c['id'], c['revision']) for c in contracts})
        for service in contracts:
            with self.subTest(contract=service['id'], revision=service['revision']):
                path = index[f"{service['id']}/{service['revision']}"]
                self.assertEqual(path, next(p for p in service_paths if p.name == path.name))
                object_operation = next((name for name, op in service['operations'].items()
                                         if isinstance(op['input'], dict) and
                                         'object' in (op['input'].get('type', []) if isinstance(op['input'].get('type'), list)
                                                      else [op['input'].get('type')])), None)
                if object_operation is not None:
                    task = {'contract': service['id'], 'revision': service['revision'],
                            'operation': object_operation, 'confirmation': False, 'permissions': []}
                    Application(self.app | {'tasks': {'candidate': task}}, contracts)
                for name, operation in service['operations'].items():
                    signature = operation['input']
                    if not isinstance(signature, dict) or 'object' not in (
                            signature.get('type', []) if isinstance(signature.get('type'), list)
                            else [signature.get('type')]):
                        task = {'contract': service['id'], 'revision': service['revision'],
                                'operation': name, 'confirmation': False, 'permissions': []}
                        with self.assertRaisesRegex(ValueError, 'named argument projection'):
                            Application(self.app | {'tasks': {'candidate': task}}, contracts)

    def test_widget_preserves_legacy_document(self):
        widget = json.loads((ROOT / 'conformance/roundtrip/fixtures/widget.json').read_text())
        for event in self.trace:
            if event['kind'] != 'invoke':
                continue
            action = self.model.as_action(event)
            projected = widget | {'actions': [action]}
            Draft202012Validator(WIDGET).validate(projected)
            self.assertEqual(self.model.from_action(projected.pop('actions')[0], event['request_id']), event)
            self.assertEqual(projected, widget)
            with self.assertRaises(ValueError):
                self.model.from_action(action | {'permissions': []}, 'foreign')

    def test_cli_and_argparse(self):
        for event in self.trace:
            if event['kind'] == 'invoke':
                argv = self.model.argv(event)
                self.assertEqual(self.model.from_argv(argv, event['request_id']), event)
        external = ['nodes', 'inspect', '--', '--node with spaces']
        parser = argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument('node')
        event = self.model.from_argv(external, 'outside')
        self.assertEqual(vars(parser.parse_args(external[2:])), event['arguments'])
        self.assertEqual(self.model.argv(event), external)
        for argv in (external[:-1], external + ['extra'], ['focus', 'activate', '--', '']):
            with self.assertRaises((ValueError, ValidationError)):
                self.model.from_argv(argv, 'bad')

    def test_definition_round_trip(self):
        doc = self.model.openrpc()
        if os.getenv('OPENRPC_META_SCHEMA'):
            from referencing import Registry
            from referencing.jsonschema import DRAFT7
            meta = json.loads(Path(os.environ['JSON_SCHEMA_TOOLS_META']).read_text())
            resource = DRAFT7.create_resource(meta)
            registry = Registry().with_resources((url, resource) for url in (meta['$id'], meta['$id'].rstrip('/')))
            schema = json.loads(Path(os.environ['OPENRPC_META_SCHEMA']).read_text())
            Draft7Validator(schema, registry=registry).validate(doc)
        self.assertEqual(Application.from_openrpc(doc, self.services), self.app)
        # An external producer can define another binding against a pinned service.
        doc['methods'][1]['name'] = 'device.show'
        imported = Application.from_openrpc(doc, self.services)
        self.assertEqual(Application(imported, self.services).openrpc(), doc)
        doc['methods'][1]['params'][0]['required'] = False
        with self.assertRaises(ValueError):
            Application.from_openrpc(doc, self.services)

    def test_external_openrpc_needs_policy(self):
        doc = {'openrpc': '1.3.2', 'info': {'title': 'controller', 'version': '1'}, 'methods': [{
            'name': 'focus.activate', 'paramStructure': 'by-name',
            'params': [{'name': 'node', 'required': True, 'schema': {'type': 'string', 'minLength': 1}}],
            'result': {'name': 'value', 'schema': {'type': 'string'}}
        }]}
        with self.assertRaises(ValueError):
            Application.from_openrpc(doc, self.services)
        self.app['tasks'] = {'focus.activate': self.app['tasks']['focus.activate']}
        imported = Application.from_openrpc(doc, self.services, mapping=self.app)
        self.assertEqual(Application(imported, self.services).openrpc(extended=False), doc)
        self.assertTrue(imported['tasks']['focus.activate']['confirmation'])
        projected = self.model.openrpc()
        projected['methods'][-1]['x-ozma-task']['confirmation'] = False
        with self.assertRaises(ValueError):
            Application.from_openrpc(projected, self.services, mapping=self.app | {'tasks': self.model.tasks})

    def test_openrpc_projection_rejects_numbers_in_boolean_fields(self):
        for field in ('confirmation', 'required'):
            with self.subTest(field=field):
                projected = self.model.openrpc()
                method = next(row for row in projected['methods']
                              if row['name'] == 'focus.activate')
                if field == 'confirmation':
                    method['x-ozma-task']['confirmation'] = 1
                else:
                    method['params'][0]['required'] = 1
                with self.assertRaisesRegex(ValueError, 'disagrees|unsupported or conflicting'):
                    Application.from_openrpc(projected, self.services, mapping=self.app)

                with self.assertRaises((ValueError, ValidationError)):
                    Application.from_openrpc(projected, self.services)

    def test_openrpc_projection_preserves_numeric_equality(self):
        projected = self.model.openrpc()
        method = next(row for row in projected['methods'] if row['name'] == 'nodes.inspect')
        method['params'][0]['schema']['minLength'] = 1.0
        imported = Application.from_openrpc(projected, self.services, mapping=self.app)
        self.assertEqual(imported, self.app)

    def test_bad_joins_and_authority(self):
        for more in ({'revision': '2'}, {'bindings': [{'surface': 'web', 'task': 'missing'}]},
                     {'bindings': [self.hints['bindings'][0] | {'confirmation': False}]},
                     {'bindings': self.hints['bindings'] + [{'surface': 'cli', 'task': 'nodes.list',
                                                             'command': ['nodes'], 'positional': []}]}):
            with self.assertRaises((ValidationError, ValueError)):
                Application(self.app, self.services, self.hints | more)
        for trace in ([self.trace[2] | {'slot': 'focus'}], [self.trace[0] | {'revision': 'stale'}],
                      [self.trace[5] | {'confirmed': True}], [self.trace[5]] * 2,
                      [self.trace[0], self.trace[-1]], [self.trace[0], self.trace[1] | {'value': 5}],
                      [self.trace[5], self.trace[6] | {'error': 'invented'}]):
            with self.assertRaises((ValidationError, ValueError)):
                self.model.replay(trace)

    def test_native_gio_activation(self):
        try:
            from gi.repository import Gio, GLib
        except ImportError:
            self.skipTest('optional PyGObject native host')
        event = self.trace[5]
        action = Gio.SimpleAction.new(event['task'], GLib.VariantType.new('a{ss}'))
        received = []
        action.connect('activate', lambda source, args: received.append(
            self.model.invoke(source.get_name(), args.unpack(), event['request_id'])))
        action.activate(GLib.Variant('a{ss}', event['arguments']))
        self.assertEqual(received, [event])
        action.set_enabled(False)
        action.activate(GLib.Variant('a{ss}', event['arguments']))
        self.assertEqual(received, [event])
