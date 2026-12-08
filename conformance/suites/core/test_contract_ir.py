# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import unittest
from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from contract_ir import NATIVE, lower, raise_json, evaluate_decision


class ContractIR(unittest.TestCase):
    def test_decimal_integer_outcomes(self):
        contract = json.loads((ROOT / 'conformance/golden/cleaning-status-contract.json').read_text())
        operation = contract['operations']['coverage']
        operation.update(output={'type': 'integer'}, decision={'facts': {}, 'cases': [],
                         'otherwise': {'return': 'NUMBER'}})
        template = json.dumps(contract)
        for token in ('1.0', '1e0'):
            source = template.replace('"NUMBER"', token)
            self.assertEqual(raise_json(lower(source, NATIVE)), source)
        with self.assertRaises(ValidationError):
            lower(template.replace('"NUMBER"', '1.5'), NATIVE)

    def test_coverage_decision(self):
        contract = json.loads((ROOT / 'conformance/golden/cleaning-status-contract.json').read_text())
        decision = contract['operations']['coverage']['decision']
        for recognized in (False, True):
            for full in (False, True):
                for mixed in (False, True):
                    facts = dict(recognized=recognized, full=full, mixed=mixed)
                    expected = ({'fail': 'unknown-pass', 'payload': None} if not recognized else
                                {'return': 'unknown' if full == mixed else 'complete' if full else 'partial'})
                    self.assertEqual(evaluate_decision(decision, facts), expected)
        with self.assertRaisesRegex(ValueError, 'missing decision facts: recognized'):
            evaluate_decision(decision, {})
        matched = evaluate_decision(decision, {'recognized': False})
        self.assertEqual(matched, {'fail': 'unknown-pass', 'payload': None})
        with self.assertRaisesRegex(ValueError, 'missing decision facts: mixed'):
            evaluate_decision(decision, {'recognized': True, 'full': False})

    def test_results_are_detached(self):
        outcome = {'return': {'items': [1]}}
        decision = {'facts': {'ok': 'success'}, 'cases': [{'when': {'ok': True}, 'then': outcome}],
                    'otherwise': outcome}
        for ok in (True, False):
            evaluate_decision(decision, {'ok': ok})['return']['items'].clear()
            self.assertEqual(evaluate_decision(decision, {'ok': ok}), {'return': {'items': [1]}})

    def test_construct_coverage_request_from_acceptance(self):
        golden = ROOT / 'conformance/golden'
        producer = json.loads(raise_json(lower((golden / 'cleaning-job-contract.json').read_text(), NATIVE)))
        consumer = json.loads(raise_json(lower((golden / 'cleaning-status-contract.json').read_text(), NATIVE)))
        coverage = consumer['operations']['coverage']
        binding = coverage['inputFrom']
        catalog = {(producer['id'], producer['revision']): producer}
        source = catalog[binding['contract'], binding['revision']]['operations'][binding['operation']]
        accepted = {'passId': 'pass-17'}
        Draft202012Validator(source['output']).validate(accepted)
        request = accepted[binding['resultField']]
        Draft202012Validator(coverage['input']).validate(request)
        self.assertEqual(request, 'pass-17')

    def test_native_contract_is_recovered_from_ir(self):
        source = (ROOT / 'conformance/golden/cleaning-status-contract.json').read_bytes()
        serialized = json.dumps(lower(source.decode(), NATIVE))
        self.assertIn('"ozma:operation"', serialized)
        self.assertEqual(source, raise_json(json.loads(serialized)).encode())

    def test_foreign_extensions_and_lexical_distinctions_survive(self):
        source = '{"paths":{"/a":{"get":{"x-test":[1.000e+12,"\\u0041"]}}},"x":1,"x":2}\r\n'
        ir = lower(source, 'openapi/3.1')
        self.assertIn('"openapi:operation"', json.dumps(ir))
        self.assertEqual(raise_json(ir), source)

    def test_invalid_term_not_silently_exported(self):
        ir = lower('42', 'json')
        ir['root']['args'][0]['op'] = 'json:string'
        with self.assertRaisesRegex(ValueError, 'invalid constructor or token placement'):
            raise_json(ir)
