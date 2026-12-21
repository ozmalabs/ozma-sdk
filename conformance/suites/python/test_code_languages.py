# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import patch

from ozma_sdk import code_languages as languages
from ozma_sdk.ozmads_code_graph import create


class LanguageProviders(unittest.TestCase):
    def test_exact_graph(self):
        self.addCleanup(languages.providers.cache_clear)
        languages.providers.cache_clear()
        with patch.object(languages.metadata, 'entry_points') as entries:
            entry = entries.return_value = [unittest.mock.Mock()]
            entry[0].name = 'sample'
            tree = {
                'path': 'lib.sample',
                'language': 'sample',
                'parser_status': 'available',
                'root': 'a',
                'nodes': {'a': {'kind': 'text', 'children': [], 'data': 'YQ=='}},
            }
            entry[0].load.return_value.return_value = create(tree)
            self.assertIsNone(languages.ingest('lib.other', b'a'))
            self.assertEqual(languages.ingest('lib.sample', b'a'), create(tree))
            with self.assertRaises(ValueError):
                languages.ingest('lib.sample', b'b')
            with self.assertRaises(ValueError):
                languages.ingest('other.sample', b'a')
            languages.providers.cache_clear()
            entries.return_value = entry * 2
            with self.assertRaises(ValueError):
                languages.providers()
