# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.delta_acceptance import evaluate, validate_contract


class DeltaAcceptanceTests(unittest.TestCase):
    def test_validate_and_detach(self):
        value = {'checks': [{'field': 'count', 'op': 'gte', 'expected': 2}], 'proof': None}
        contract = validate_contract(value)
        contract['checks'][0]['expected'] = 99
        self.assertEqual(value['checks'][0]['expected'], 2)

    def test_strict_contract_shape_and_types(self):
        invalid = [
            [],
            {'checks': [], 'proof': None},
            {'checks': [{'field': 'x', 'op': 'eq', 'expected': 1}], 'proof': None, 'extra': 1},
            {'checks': [{'field': True, 'op': 'eq', 'expected': 1}], 'proof': None},
            {'checks': [{'field': 'x', 'op': 'gte', 'expected': True}], 'proof': None},
            {'checks': [{'field': 'x', 'op': 'eq', 'expected': []}], 'proof': None},
        ]
        for contract in invalid:
            with self.subTest(contract=contract), self.assertRaises(ValueError):
                validate_contract(contract)

    def test_checks_fail_closed_and_use_strict_equality(self):
        contract = {'checks': [{'field': 'count', 'op': 'eq', 'expected': 1}], 'proof': None}
        self.assertTrue(evaluate(contract, {'count': 1}))
        self.assertFalse(evaluate(contract, {'count': True}))
        self.assertFalse(evaluate(contract, {}))
        ordered = {'checks': [{'field': 'count', 'op': 'lte', 'expected': 2}], 'proof': None}
        self.assertTrue(evaluate(ordered, {'count': 2}))
        self.assertFalse(evaluate(ordered, {'count': '1'}))

    def test_proof_is_required_true_and_receives_detached_values(self):
        contract = {'checks': [{'field': 'ok', 'op': 'eq', 'expected': True}], 'proof': 'p'}
        facts = {'ok': True}
        seen = []

        def proof(c, f):
            seen.append((c, f))
            c['checks'].clear()
            f['ok'] = False
            return True

        self.assertFalse(evaluate(contract, facts))
        self.assertFalse(evaluate(contract, facts, proofs={'p': lambda *_: 1}))
        self.assertTrue(evaluate(contract, facts, proofs={'p': proof}))
        self.assertEqual(facts, {'ok': True})
        self.assertEqual(contract['checks'][0]['field'], 'ok')
        self.assertFalse(evaluate(contract, facts, proofs={'p': lambda *_: False}))

    def test_rejects_non_json_facts(self):
        contract = {'checks': [{'field': 'x', 'op': 'eq', 'expected': None}], 'proof': None}
        with self.assertRaises(ValueError):
            evaluate(contract, {'x': float('nan')})
        with self.assertRaises(ValueError):
            evaluate(contract, [('x', None)])


if __name__ == '__main__':
    unittest.main()
