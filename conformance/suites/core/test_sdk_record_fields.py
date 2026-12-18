# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_record_fields as fields


class SDKRecordFields(unittest.TestCase):
    def _fixture_root(self, directory):
        root = Path(directory)
        spec = root / 'spec'
        (spec / 'meta').mkdir(parents=True)
        subject = 'org.example.record/1'
        schema_path = spec / 'schemas/record.schema.json'
        schema_path.parent.mkdir(parents=True)
        schema = {
            '$id': subject,
            '$defs': {'record': {
                'type': 'object',
                'properties': {
                    'required': {'type': 'string'},
                    'optional': {'type': 'integer', 'minimum': 0},
                    'a/b~c': {'type': 'null', 'default': None},
                    'recursive': {'allOf': [{'$ref': '#/$defs/record'}]},
                    'trueSchema': True,
                    'falseSchema': False,
                    'alternatives': {
                        'oneOf': [
                            {'type': 'string', 'minLength': 2, 'default': None,
                             'const': None, 'enum': [None, 'x'], '$ref': '#/$defs/record'},
                            {'anyOf': [True, False, {'type': 'integer', 'maximum': 5,
                                                     '$ref': '#/$defs/record'}]},
                        ],
                    },
                },
                'required': ['required'],
            }},
        }
        schema_path.write_text(json.dumps(schema))
        (spec / 'registry.json').write_text(json.dumps({
            'schemas': [{'id': subject, 'document': 'schemas/record.schema.json'}],
        }))
        (spec / 'meta/invariants.json').write_text(json.dumps({
            'version': 1,
            'rules': [{'id': 'fixture.record', 'subject': subject,
                       'pointer': '/$defs/record'}],
        }))
        return root, schema_path, schema

    @staticmethod
    def _field(record, name):
        return next(item for item in record['fields'] if item['name'] == name)

    def test_real_corpus_indexes_seven_ledger_selected_records_deterministically(self):
        first = fields.build_index(ROOT)
        self.assertEqual(first, fields.build_index(ROOT))
        self.assertEqual(first['format'], 'org.ozma.sdk-record-fields/1')
        self.assertEqual({record['rule_id'] for record in first['records']}, {
            'application.task', 'interface.application', 'interface.control', 'resource.lease',
            'resource.observation', 'resource.event', 'instruction.acceptance',
        })
        self.assertEqual(len(first['records']), 7)
        for record in first['records']:
            self.assertTrue(record['schema_path'].startswith('spec/'))
            self.assertTrue(record['record_pointer'].startswith('/'))
            self.assertTrue(record['fields'])
            self.assertTrue(all(item['pointer'].startswith(record['record_pointer'] + '/properties/')
                                for item in record['fields']))
        lease = next(record for record in first['records'] if record['rule_id'] == 'resource.lease')
        host_epoch = self._field(lease, 'hostEpoch')
        self.assertEqual(host_epoch['refs'], [{
            'pointer': '/$defs/lease/properties/hostEpoch/$ref',
            'value': '#/$defs/positive',
        }])
        control = next(record for record in first['records'] if record['rule_id'] == 'interface.control')
        target = self._field(control, 'target')
        self.assertEqual([branch['pointer'] for branch in target['branches']['oneOf']], [
            '/$defs/control/properties/target/oneOf/0',
            '/$defs/control/properties/target/oneOf/1',
        ])

    def test_escaped_field_pointer_recursive_ref_and_absent_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _ = self._fixture_root(directory)
            record = fields.build_index(root)['records'][0]
            escaped = self._field(record, 'a/b~c')
            self.assertEqual(escaped['pointer'], '/$defs/record/properties/a~1b~0c')
            self.assertTrue(escaped['required'] is False)
            self.assertEqual(escaped['declared_type'], {'present': True, 'value': 'null'})
            self.assertEqual(escaped['default'], {'present': True, 'value': None})

            optional = self._field(record, 'optional')
            self.assertFalse(optional['required'])
            self.assertEqual(optional['declared_type'], {'present': True, 'value': 'integer'})
            self.assertEqual(optional['default'], {'present': False})
            self.assertEqual(optional['bounds'], {'minimum': 0})

            recursive = self._field(record, 'recursive')
            self.assertEqual(recursive['refs'], [{
                'pointer': '/$defs/record/properties/recursive/allOf/0/$ref',
                'value': '#/$defs/record',
            }])

    def test_boolean_schemas_and_ordered_nested_alternatives_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _ = self._fixture_root(directory)
            record = fields.build_index(root)['records'][0]

            for name, expected in [('trueSchema', True), ('falseSchema', False)]:
                projected = self._field(record, name)
                self.assertEqual(projected['schema_kind'], 'boolean')
                self.assertIs(projected['boolean_schema'], expected)
                self.assertEqual(projected['declared_type'], {'present': False})

            alternatives = self._field(record, 'alternatives')
            branches = alternatives['branches']['oneOf']
            self.assertEqual([branch['pointer'] for branch in branches], [
                '/$defs/record/properties/alternatives/oneOf/0',
                '/$defs/record/properties/alternatives/oneOf/1',
            ])
            first = branches[0]['schema']
            self.assertEqual(first['declared_type'], {'present': True, 'value': 'string'})
            self.assertEqual(first['bounds'], {'minLength': 2})
            self.assertEqual(first['default'], {'present': True, 'value': None})
            self.assertEqual(first['const'], {'present': True, 'value': None})
            self.assertEqual(first['enum'], {'present': True, 'value': [None, 'x']})
            self.assertEqual(first['refs'], [{
                'pointer': '/$defs/record/properties/alternatives/oneOf/0/$ref',
                'value': '#/$defs/record',
            }])

            nested = branches[1]['schema']['branches']['anyOf']
            self.assertEqual([branch['pointer'] for branch in nested], [
                '/$defs/record/properties/alternatives/oneOf/1/anyOf/0',
                '/$defs/record/properties/alternatives/oneOf/1/anyOf/1',
                '/$defs/record/properties/alternatives/oneOf/1/anyOf/2',
            ])
            self.assertIs(nested[0]['schema']['boolean_schema'], True)
            self.assertIs(nested[1]['schema']['boolean_schema'], False)
            self.assertEqual(nested[2]['schema']['bounds'], {'maximum': 5})
            self.assertEqual(nested[2]['schema']['refs'][0]['value'], '#/$defs/record')

    def test_malformed_union_containers_and_branches_are_rejected(self):
        malformed = [None, {}, 'bad', [], [42]]
        for keyword in ('oneOf', 'anyOf'):
            for value in malformed:
                with self.subTest(keyword=keyword, value=value), tempfile.TemporaryDirectory() as directory:
                    root, schema_path, schema = self._fixture_root(directory)
                    changed = copy.deepcopy(schema)
                    changed['$defs']['record']['properties']['alternatives'] = {keyword: value}
                    schema_path.write_text(json.dumps(changed))
                    message = (f'malformed {keyword} branch' if value == [42]
                               else f'malformed {keyword} alternatives')
                    with self.assertRaisesRegex(ValueError, message):
                        fields.build_index(root)

    def test_selection_uses_graph_pointer_syntax_and_unique_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root, path, schema = self._fixture_root(directory)
            ledger_path = root / 'spec/meta/invariants.json'
            ledger = json.loads(ledger_path.read_text())
            schema['allOf'] = [schema['$defs']['record']]
            path.write_text(json.dumps(schema))
            for index in ['0', '٠', '00']:
                ledger['rules'][0]['pointer'] = '/allOf/' + index
                ledger_path.write_text(json.dumps(ledger))
                if index == '0':
                    self.assertEqual(len(fields.build_index(root)['records']), 1)
                else:
                    with self.assertRaisesRegex(ValueError, 'array pointer'):
                        fields.build_index(root)
            ledger['rules'][0]['pointer'] = '/allOf/0'
            ledger['rules'] *= 2
            ledger_path.write_text(json.dumps(ledger))
            with self.assertRaisesRegex(ValueError, 'duplicate rule ID'):
                fields.build_index(root)
            registry = root / 'spec/registry.json'
            rows = json.loads(registry.read_text())
            rows['schemas'] *= 2
            registry.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, 'duplicate schema ID'):
                fields.build_index(root)

    def test_required_and_explicit_null_default_mutations_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root, schema_path, schema = self._fixture_root(directory)
            initial = fields.build_index(root)['records'][0]
            optional = self._field(initial, 'optional')
            self.assertFalse(optional['required'])
            self.assertEqual(optional['default'], {'present': False})

            changed = copy.deepcopy(schema)
            changed['$defs']['record']['required'].append('optional')
            changed['$defs']['record']['properties']['optional']['default'] = None
            schema_path.write_text(json.dumps(changed))
            updated = fields.build_index(root)['records'][0]
            optional = self._field(updated, 'optional')
            self.assertTrue(optional['required'])
            self.assertEqual(optional['default'], {'present': True, 'value': None})


if __name__ == '__main__':
    unittest.main()
