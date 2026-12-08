# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import evaluate_decision
from schema_registry import load_registry
from tempfile import TemporaryDirectory


class Snapshot(unittest.TestCase):
    def test_registry_resolves(self):
        spec = SDK / 'spec'
        index = load_registry(spec)
        documents = json.loads((spec / 'registry.json').read_text())['documents']
        for row in documents:
            self.assertEqual(index[row['id']], spec / row['path'])
        rows = json.loads((spec / 'registry.json').read_text())['schemas']
        catalog = {row['id']: row for row in rows}
        self.assertEqual(len(rows), len(catalog))
        for row in rows:
            expected = spec / row['document'] if 'document' in row else None
            self.assertEqual(index[row['id']], expected, row)
        for schema in (spec / 'schemas').rglob('*.json'):
            data = json.loads(schema.read_text())
            self.assertEqual(index[data['$id']], schema)
            marker = data.get('properties', {}).get('schema', {}).get('const')
            if marker and marker.startswith('org.ozma.'):
                self.assertEqual(catalog[marker]['document'], str(schema.relative_to(spec)))

        with self.assertRaises(KeyError):
            index['https://ozma.dev/schemas/display/ir-v1.schema.json']

        self.assertEqual(index['repository-context/draft-1'],
                         spec / 'contracts/repository-context-draft-1.json')
        for kind in ('request', 'result'):
            target = spec / f'contracts/inference/{kind}.schema.json'
            self.assertEqual(index[f'ozagia.ozma.inference.{kind}.v1'], target)
            self.assertEqual(index[f'https://ozma.dev/contracts/inference/{kind}.schema.json'], target)
            self.assertEqual(index[f'https://ozagia.local/contracts/ozma-inference-v1/{kind}.schema.json'], target)

    def test_ambiguous_alias_fails_loading(self):
        with TemporaryDirectory() as directory:
            spec = Path(directory)
            (spec / 'a.schema.json').write_text(json.dumps({'$id': 'duplicate'}))
            (spec / 'registry.json').write_text(json.dumps({
                'schemas': [{'id': 'duplicate'}],
                'documents': [{'id': 'alias', 'path': 'a.schema.json'}],
            }))
            with self.assertRaisesRegex(ValueError, 'ambiguous identifier: duplicate'):
                load_registry(spec)

    def test_registered_schema_requires_id(self):
        with TemporaryDirectory() as directory:
            spec = Path(directory)
            (spec / 'custom.json').write_text(json.dumps({'type': 'object'}))
            (spec / 'registry.json').write_text(json.dumps({
                'schemas': [{'id': 'example', 'document': 'custom.json'}],
                'documents': [],
            }))
            with self.assertRaisesRegex(ValueError, r'schema without \$id: custom.json'):
                load_registry(spec)
            (spec / 'custom.json').write_text(json.dumps({'$id': 'urn:example'}))
            self.assertEqual(load_registry(spec)['urn:example'], (spec / 'custom.json').resolve())

    def test_reference_side_of_private_binding(self):
        golden = SDK / 'conformance/golden'
        contract = json.loads((golden / 'cleaning-status-contract.json').read_text())
        wire = json.loads((golden / 'coverage-private-binding.json').read_text())
        self.assertEqual((contract['id'], contract['revision']), (wire['contract'], wire['revision']))
        decision = contract['operations'][wire['operation']]['decision']
        for row in wire['cases']:
            self.assertEqual(evaluate_decision(decision, row['facts']), row['expected'])
