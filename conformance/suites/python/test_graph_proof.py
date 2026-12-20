# SPDX-License-Identifier: MIT
import base64
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from ozma_sdk import ozmads_code_graph as graph
from ozma_sdk.graph_admission import z3_contract_gate
from ozma_sdk.graph_proof import verify
from ozma_sdk.ozmads_objects import ObjectError, Objects


@unittest.skipUnless(importlib.util.find_spec('z3'), 'requires z3-solver')
class IntegerProof(unittest.TestCase):
    def test_equivalence_and_unbounded_defect(self):
        self.assertTrue(verify('n <= 8', 'n < 9'))
        self.assertFalse(verify('n <= 8 or n == 1000000000', 'n <= 8'))

    def test_rejects_malformed_and_unsupported(self):
        for expr in ('__import__("os")', 'n * n', 'n[0]', 'n <=', 'n', 'n and n < 9', '(n < 1) + 1 == n'):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                verify(expr, 'n <= 8')

    def test_graph_admission_returns_contract_and_validator(self):
        contract, validator = z3_contract_gate('program.json', 'n <= 8', rule='integer-proof/1')
        fixture = Path(__file__).resolve().parents[2] / 'golden/code-graph-draft-1.json'
        doc = json.loads(fixture.read_bytes())
        tree = graph.current(doc)
        tree['language'] = 'python'
        tree['nodes']['b'].update(kind='source', data='')
        # Populate the fixture's source node with the supported expression.
        tree['nodes']['b']['data'] = base64.b64encode(b'2*n < 18').decode()
        candidate = json.dumps(graph.create(tree, authority='graph')).encode()
        self.assertTrue(contract.accepts(validator({'program.json': candidate})))
        valid = candidate
        tree['nodes']['b']['data'] = base64.b64encode(b'n <= 8 or n == 1000000000').decode()
        candidate = json.dumps(graph.create(tree, authority='graph')).encode()
        self.assertFalse(validator({'program.json': candidate}))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'db'
            store = Objects(path, validators={contract.rule: validator})
            store.create('predicates', rule=contract)
            seq = store.put('predicates', 'program.json', valid)['revision']
            with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
                store.put('predicates', 'program.json', candidate)
            self.assertEqual(store.get('predicates', 'program.json')['seq'], seq)
            self.assertEqual(store.approval('predicates', seq)['claim'], contract.claim)
            _, wrong = z3_contract_gate('program.json', 'n <= 8 or n == 1000000000', rule=contract.rule)
            with self.assertRaisesRegex(ObjectError, 'EvidenceMismatch'):
                Objects(path, validators={contract.rule: wrong}).put('predicates', 'program.json', candidate)
