# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_operations as operations


class SDKOperations(unittest.TestCase):
    def _fixture_root(self, directory):
        root = Path(directory)
        spec = root / 'spec'
        (spec / 'meta').mkdir(parents=True)
        contract_path = spec / 'contracts/fixture.json'
        contract_path.parent.mkdir(parents=True)
        contract = {
            'schema': 'org.ozma.service-contract/1',
            'id': 'fixture',
            'revision': 'draft/1',
            'operations': {
                'a/b~c': {
                    'pattern': 'read',
                    'effects': [],
                    'input': {'type': 'object', 'properties': {
                        'id~/x': {'$ref': 'https://example.invalid/payload'},
                    }},
                    'output': {'type': 'string'},
                    'failures': {'bad/code~': {'const': None}},
                    'profiles': [{'language': 'json', 'artifact': 'request', 'required': True}],
                    'inputFrom': {'contract': 'other', 'revision': '1',
                                  'operation': 'read', 'resultField': 'value'},
                },
                'write': {
                    'pattern': 'write', 'effects': ['change'], 'repeatSafe': False,
                    'input': True, 'output': False, 'failures': {},
                },
            },
        }
        for operation in contract['operations'].values():
            operation.update(description={'purpose': 'Offline test'}, assumes=[], guarantees=[])
        contract_path.write_text(json.dumps(contract))
        (spec / 'registry.json').write_text(json.dumps({
            'schemas': [],
            'documents': [{'id': 'fixture/draft/1', 'path': 'contracts/fixture.json'}],
        }))
        return root, contract_path, contract

    @staticmethod
    def _operation(index, name, contract_id='fixture'):
        return next(item for item in index['operations']
                    if item['contract_id'] == contract_id and item['operation'] == name)

    def test_real_service_contracts_are_indexed_deterministically(self):
        result = operations.build_index(ROOT)
        self.assertEqual(result, operations.build_index(ROOT))
        self.assertEqual(result['format'], 'org.ozma.sdk-operations/1')
        self.assertTrue(result['operations'])

        repository_context = self._operation(result, 'taskContext', 'repository-context')
        self.assertEqual(repository_context['revision'], 'draft-1')
        self.assertEqual(repository_context['contract_id_pointer'], '/id')
        self.assertEqual(repository_context['revision_pointer'], '/revision')
        self.assertEqual(repository_context['facts']['pattern']['value'], 'read')
        self.assertTrue(repository_context['facts']['repeatSafe']['value'])
        self.assertTrue(repository_context['facts']['input']['schema']['index']['declared_type']['present'])
        self.assertTrue(repository_context['facts']['failures']['entries'])

        graph_operations = self._operation(result, 'isAncestor', 'git-graph')
        self.assertEqual(graph_operations['facts']['repeatSafe'], {
            'present': False, 'pointer': graph_operations['pointer'] + '/repeatSafe',
        })
        self.assertFalse(self._operation(result, 'cancel', 'ozagia-console')['facts']['repeatSafe']['value'])

    def test_operation_identity_pointers_facts_and_external_payload_refs_are_literal(self):
        with tempfile.TemporaryDirectory() as directory:
            root, _, _ = self._fixture_root(directory)
            index = operations.build_index(root)
            item = self._operation(index, 'a/b~c')
            self.assertEqual(item['pointer'], '/operations/a~1b~0c')
            self.assertEqual(item['contract_id'], 'fixture')
            self.assertEqual(item['revision'], 'draft/1')
            self.assertEqual(item['facts']['input']['pointer'], item['pointer'] + '/input')
            self.assertEqual(item['facts']['input']['schema']['index']['refs'], [{
                'pointer': item['pointer'] + '/input/properties/id~0~1x/$ref',
                'value': 'https://example.invalid/payload',
            }])
            failure = item['facts']['failures']['entries'][0]
            self.assertEqual(failure['pointer'], item['pointer'] + '/failures/bad~1code~0')
            self.assertIsNone(failure['schema']['source']['const'])
            self.assertEqual(item['facts']['profiles']['value'][0]['artifact'], 'request')
            self.assertEqual(item['facts']['inputFrom']['value']['resultField'], 'value')

            missing = self._operation(index, 'a/b~c')['facts']['repeatSafe']
            explicit_false = self._operation(index, 'write')['facts']['repeatSafe']
            self.assertEqual(missing['present'], False)
            self.assertEqual(explicit_false['present'], True)
            self.assertIs(explicit_false['value'], False)

    def test_operation_mutations_are_reflected_without_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root, contract_path, contract = self._fixture_root(directory)
            changed = copy.deepcopy(contract)
            operation = changed['operations']['a/b~c']
            operation['pattern'] = 'call'
            operation['effects'] = ['read-value']
            operation['repeatSafe'] = False
            operation['input']['properties']['count'] = {'type': 'integer', 'minimum': 2}
            operation['output']['enum'] = [0, False, None]
            operation['failures']['bad/code~']['const'] = False
            operation['profiles'][0]['required'] = False
            operation['inputFrom']['resultField'] = 'next'
            contract_path.write_text(json.dumps(changed))

            item = self._operation(operations.build_index(root), 'a/b~c')
            self.assertEqual(item['facts']['pattern']['value'], 'call')
            self.assertEqual(item['facts']['effects']['value'], ['read-value'])
            self.assertIs(item['facts']['repeatSafe']['value'], False)
            input_schema = item['facts']['input']['schema']
            self.assertEqual(input_schema['source']['properties']['count']['minimum'], 2)
            self.assertEqual(item['facts']['output']['schema']['source']['enum'], [0, False, None])
            self.assertIs(item['facts']['failures']['entries'][0]['schema']['source']['const'], False)
            self.assertIs(item['facts']['profiles']['value'][0]['required'], False)
            self.assertEqual(item['facts']['inputFrom']['value']['resultField'], 'next')

    def test_cleaning_contracts_and_external_profile_requirement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = root / 'spec'
            spec.mkdir()
            rows = []
            for name in ('cleaning-job', 'cleaning-status'):
                path = ROOT / f'conformance/golden/{name}-contract.json'
                contract = json.loads(path.read_text())
                (spec / path.name).write_bytes(path.read_bytes())
                rows.append({'id': name + '/' + contract['revision'], 'path': path.name})
            (spec / 'registry.json').write_text(json.dumps({'schemas': [], 'documents': rows}))
            result = operations.build_index(root)
            self.assertEqual(len(result['operations']), 2)
            coverage = self._operation(result, 'coverage', 'cleaning-status')['facts']
            self.assertEqual(coverage['inputFrom']['value']['resultField'], 'passId')
            path = spec / rows[0]['path']
            job = json.loads(path.read_text())
            start = job['operations']['start']
            del start['repeatSafe']
            path.write_text(json.dumps(job))
            item = self._operation(operations.build_index(root), 'start', 'cleaning-job')
            self.assertFalse(item['facts']['repeatSafe']['present'])
            start.update(pattern='external', profiles=[dict(language='x', artifact='local', required=False)])
            path.write_text(json.dumps(job))
            with self.assertRaisesRegex(ValueError, 'contains'):
                operations.build_index(root)
            start['profiles'][0]['required'] = True
            path.write_text(json.dumps(job))
            self.assertEqual(len(operations.build_index(root)['operations']), 2)

    def test_malformed_contract_operation_facts_fail_closed(self):
        mutations = [
            ('repeatSafe', 0, 'repeatSafe must be boolean'),
            ('effects', 'write', 'invalid operation effects'),
            ('pattern', 'unknown', 'invalid operation pattern'),
            ('input', 'payload', 'input must be a schema'),
            ('failures', [], 'failures must be an object'),
            ('profiles', {}, 'profiles must be an array'),
            ('inputFrom', {'contract': 'only'}, 'invalid operation inputFrom'),
        ]
        for keyword, value, message in mutations:
            with self.subTest(keyword=keyword), tempfile.TemporaryDirectory() as directory:
                root, contract_path, contract = self._fixture_root(directory)
                changed = copy.deepcopy(contract)
                changed['operations']['a/b~c'][keyword] = value
                contract_path.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, message):
                    operations.build_index(root)


if __name__ == '__main__':
    unittest.main()
