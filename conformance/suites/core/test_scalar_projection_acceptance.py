# SPDX-License-Identifier: MIT
"""Acceptance coverage for scalar SDK service signatures at app boundaries."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from application_interaction import Application


class ScalarProjectionAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contracts = [json.loads(path.read_text()) for path in (
            ROOT / 'spec/contracts/git-graph-draft-1.json',
            ROOT / 'spec/contracts/item-catalog-draft-1.json',
            ROOT / 'spec/contracts/item-store-draft-1.json',
            ROOT / 'spec/contracts/storage-open-draft-1.json',
        )]

    def test_registered_scalar_contracts_are_explicitly_unsupported(self):
        expected = {
            ('git-graph', 'resolveRef'), ('git-graph', 'readObject'),
            ('git-graph', 'lookupBranchReceipt'), ('item-store', 'resolve'),
            ('item-store', 'lookupReceipt'), ('storage-open', 'read'),
            ('storage-open', 'close'),
        }
        catalog = {(c['id'], op): body for c in self.contracts
                   for op, body in c['operations'].items()}
        self.assertTrue(expected <= catalog.keys())
        for contract, operation in expected:
            with self.subTest(contract=contract, operation=operation):
                op = catalog[contract, operation]
                self.assertNotEqual(op['input'].get('type'), 'object')
                app = {'schema': 'org.ozma.application/1', 'app_id': 'scalar-test',
                       'revision': '1', 'state': {},
                       'tasks': {'scalar': {'contract': contract, 'revision': 'draft-1',
                                            'operation': operation, 'permissions': ['sensitive.read'],
                                            'confirmation': True}}}
                with self.assertRaisesRegex(ValueError, 'named argument projection required'):
                    Application(app, self.contracts)

    def test_openrpc_import_requires_trusted_mapping_for_policy(self):
        # OpenRPC has no representation for app permissions/confirmation; even a
        # valid scalar-shaped external method cannot supply those policy fields.
        document = {'openrpc': '1.3.2', 'info': {'title': 'scalar-test', 'version': '1'},
                    'methods': [{'name': 'scalar', 'paramStructure': 'by-name',
                                 'params': [{'name': 'value', 'schema': {'type': 'string'},
                                             'required': True}],
                                 'result': {'name': 'value', 'schema': {'type': 'string'}}}]}
        with self.assertRaisesRegex(ValueError, 'missing trusted application mapping'):
            Application.from_openrpc(document, self.contracts)
        # Trusted mapping retains policy, but cannot authorize a lossy projection.
        app = {'schema': 'org.ozma.application/1', 'app_id': 'scalar-test',
               'revision': '1', 'state': {},
               'tasks': {'scalar': {'contract': 'git-graph', 'revision': 'draft-1',
                                    'operation': 'resolveRef', 'permissions': ['git.read'],
                                    'confirmation': True}}}
        with self.assertRaisesRegex(ValueError, 'named argument projection required'):
            Application.from_openrpc(document, self.contracts, mapping=app)
