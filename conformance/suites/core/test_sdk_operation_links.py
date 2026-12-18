# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_operation_links as links
import sdk_operations


class SDKOperationLinks(unittest.TestCase):
    def _cleaning_index(self, directory):
        root = Path(directory)
        spec = root / 'spec'
        spec.mkdir(parents=True)
        rows = []
        for contract_name in ('cleaning-job', 'cleaning-status'):
            source = ROOT / f'conformance/golden/{contract_name}-contract.json'
            contract = json.loads(source.read_text())
            target = spec / source.name
            target.write_bytes(source.read_bytes())
            rows.append({'id': contract['id'] + '/' + contract['revision'], 'path': target.name})
        (spec / 'registry.json').write_text(json.dumps({'schemas': [], 'documents': rows}))
        return sdk_operations.build_index(root)

    def _escaped_index(self, directory):
        root = Path(directory)
        spec = root / 'spec'
        spec.mkdir(parents=True)
        producer = {
            'schema': 'org.ozma.service-contract/1', 'id': 'source', 'revision': 'v/1',
            'operations': {'produce/a~': {
                'description': {'purpose': 'Produce a value'}, 'pattern': 'read',
                'input': {'type': 'object'},
                'output': {'type': 'object', 'properties': {'a/b~c': {'type': 'string'}}},
                'failures': {}, 'assumes': [], 'guarantees': [],
            }},
        }
        consumer = {
            'schema': 'org.ozma.service-contract/1', 'id': 'sink', 'revision': 'v2',
            'operations': {'consume': {
                'description': {'purpose': 'Consume a value'}, 'pattern': 'call',
                'input': {'type': 'string'}, 'output': {'type': 'null'},
                'failures': {}, 'assumes': [], 'guarantees': [],
                'inputFrom': {'contract': 'source', 'revision': 'v/1',
                              'operation': 'produce/a~', 'resultField': 'a/b~c'},
            }},
        }
        rows = []
        for contract in (producer, consumer):
            name = contract['id'] + '.json'
            (spec / name).write_text(json.dumps(contract))
            rows.append({'id': contract['id'] + '/' + contract['revision'], 'path': name})
        (spec / 'registry.json').write_text(json.dumps({'schemas': [], 'documents': rows}))
        return sdk_operations.build_index(root)

    def test_cleaning_contract_input_from_resolves_success_output_property(self):
        with tempfile.TemporaryDirectory() as directory:
            operation_index = self._cleaning_index(directory)
            report = links.build_report(operation_index)
            self.assertEqual(report['format'], 'org.ozma.sdk-operation-links/1')
            self.assertEqual(len(report['links']), 1)
            link = report['links'][0]
            self.assertEqual(link['status'], 'resolved')
            self.assertEqual(link['consumer'], {
                'contract': 'cleaning-status', 'revision': 'draft-2', 'operation': 'coverage',
            })
            self.assertEqual(link['producer'], {
                'contract': 'cleaning-job', 'revision': 'draft-1', 'operation': 'start',
            })
            self.assertEqual(link['result_field'], 'passId')
            self.assertEqual(link['result_field_pointer'],
                             '/operations/start/output/properties/passId')
            self.assertTrue(link['required'])
            self.assertFalse(any('compatibility' in key or 'runtime' in key for key in report))

    def test_wrong_revision_and_failure_only_field_are_explicitly_unresolved(self):
        for mutation, reason in [('revision', 'producer_operation_absent'),
                                 ('failure-only', 'success_output_property_absent')]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                index = self._cleaning_index(directory)
                consumer = next(item for item in index['operations']
                                if item['contract_id'] == 'cleaning-status')
                value = consumer['facts']['inputFrom']['value']
                if mutation == 'revision':
                    value['revision'] = 'draft-2'
                else:
                    value['resultField'] = 'unknown-room'
                report = links.build_report(index)
                self.assertEqual(report['links'][0]['status'], 'unresolved')
                self.assertEqual(report['links'][0]['reason'], reason)

    def test_reject_misdirected_evidence_and_forbidden_property(self):
        with tempfile.TemporaryDirectory() as directory:
            index = self._cleaning_index(directory)
            producer, consumer = index['operations']
            for item, key in [(producer, 'output'), (consumer, 'inputFrom')]:
                fact = item['facts'][key]
                original = fact['pointer']
                fact['pointer'] = item['pointer'] + '/failures'
                with self.assertRaisesRegex(ValueError, 'pointer'):
                    links.build_report(index)
                fact['pointer'] = original
            producer['facts']['output']['schema']['source']['properties']['passId'] = False
            self.assertEqual(links.build_report(index)['links'][0]['status'], 'unresolved')

    def test_escaped_operation_and_result_field_pointers_are_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            report = links.build_report(self._escaped_index(directory))
            self.assertEqual(len(report['links']), 1)
            link = report['links'][0]
            self.assertEqual(link['status'], 'resolved')
            self.assertEqual(link['producer_pointer'], '/operations/produce~1a~0')
            self.assertEqual(link['result_field_pointer'],
                             '/operations/produce~1a~0/output/properties/a~1b~0c')
            self.assertFalse(link['required'])

    def test_absent_ambiguous_and_unsupported_producers_are_unresolved(self):
        with tempfile.TemporaryDirectory() as directory:
            index = self._escaped_index(directory)
            consumer = next(item for item in index['operations'] if item['contract_id'] == 'sink')
            consumer['facts']['inputFrom']['value']['revision'] = 'missing'
            self.assertEqual(links.build_report(index)['links'][0]['reason'],
                             'producer_operation_absent')

        with tempfile.TemporaryDirectory() as directory:
            index = self._escaped_index(directory)
            producer = next(item for item in index['operations'] if item['contract_id'] == 'source')
            index['operations'].append(copy.deepcopy(producer))
            self.assertEqual(links.build_report(index)['links'][0]['reason'],
                             'producer_operation_ambiguous')

        with tempfile.TemporaryDirectory() as directory:
            index = self._escaped_index(directory)
            producer = next(item for item in index['operations'] if item['contract_id'] == 'source')
            producer['facts']['output']['schema']['source'] = {'$ref': 'https://example.invalid/output'}
            self.assertEqual(links.build_report(index)['links'][0]['reason'],
                             'unsupported_success_output_shape')


if __name__ == '__main__':
    unittest.main()
