# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import capability_catalog as catalog


class CapabilityCatalog(unittest.TestCase):
    def test_code_provider_and_suffix_descriptions(self):
        with patch.object(catalog.code_languages, 'providers', return_value={'.py': object()}):
            actual = catalog.describe('src/main.py')
        self.assertEqual(actual['format'], 'code-graph')
        self.assertEqual(actual['actions'], ['inspect', 'graph', 'validate', 'observe', 'preview'])
        self.assertEqual(set(actual['operations']), {'rename', 'integer'})
        self.assertIn('graph_head', actual['constraints']['requires'])
        self.assertFalse(actual['effects']['workspace_io'])
        self.assertEqual(catalog.describe('x.custom', code_suffixes=('.custom',))['format'], 'code-graph')

    def test_document_and_unsupported(self):
        value = catalog.describe('notes.md')
        self.assertIsNotNone(value)
        self.assertTrue(value['actions'])
        self.assertIsNone(catalog.describe('unknown.opaque'))

    def test_envelope_revision_local_provenance(self):
        graph = {'nodes': []}
        result = catalog.envelope(
            'src/main.py', 'r1', graph, resource_id='resource-1', authority='source', code_suffixes=('.py',)
        )
        self.assertEqual(result['resource'], {'id': 'resource-1', 'path': 'src/main.py'})
        self.assertEqual(result['revision'], 'r1')
        self.assertIs(result['graph'], graph)
        self.assertEqual(result['provenance'], {'authority': 'source', 'addressing': 'revision-local'})

    def test_unsupported_envelope_fails(self):
        with self.assertRaises(ValueError):
            catalog.envelope('x.opaque', 'r1', {})


if __name__ == '__main__':
    unittest.main()
