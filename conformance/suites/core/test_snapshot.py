# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / 'tools'))
from contract_ir import evaluate_decision


class Snapshot(unittest.TestCase):
    def test_registry_resolves(self):
        spec = SDK / 'spec'
        rows = json.loads((spec / 'registry.json').read_text())['schemas']
        catalog = {row['id']: row for row in rows}
        self.assertEqual(len(rows), len(catalog))
        for row in rows:
            if 'document' in row:
                self.assertTrue((spec / row['document']).is_file(), row)
        for schema in (spec / 'schemas').rglob('*.json'):
            marker = json.loads(schema.read_text()).get('properties', {}).get('schema', {}).get('const')
            if marker and marker.startswith('org.ozma.'):
                self.assertEqual(catalog[marker]['document'], str(schema.relative_to(spec)))

    def test_reference_side_of_private_binding(self):
        golden = SDK / 'conformance/golden'
        contract = json.loads((golden / 'cleaning-status-contract.json').read_text())
        wire = json.loads((golden / 'coverage-private-binding.json').read_text())
        self.assertEqual((contract['id'], contract['revision']), (wire['contract'], wire['revision']))
        decision = contract['operations'][wire['operation']]['decision']
        for row in wire['cases']:
            self.assertEqual(evaluate_decision(decision, row['facts']), row['expected'])
