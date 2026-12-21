# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import Mock, patch

from ozma_sdk import representations as r


class Representations(unittest.TestCase):
    def test_markdown(self):
        raw = b'\xef\xbb\xbf# Main\r\n## Next\r\nOld\r\n'
        doc = r.Resource('notes.markdown', raw)
        self.assertTrue(doc.validate())
        self.assertEqual(doc.graph()['sections'][1]['title'], 'Next')
        ops = [{'op': 'replace_section_body', 'section': ['Main', 'Next'], 'text': 'New'}]
        output, receipt = doc.preview(ops, expected=doc.revision)
        self.assertEqual(output, raw.replace(b'Old', b'New'))
        self.assertEqual(doc.data, raw)
        for change in (
            {'section': 'Main'},
            {'section': 'Main', 'text': None},
            {'section': 'Main', 'text': '', 'typo': True},
        ):
            with self.assertRaises(ValueError):
                doc.preview([{'op': 'replace_section_body', **change}], expected=doc.revision)
        with self.assertRaises(ValueError):
            doc.preview(ops, expected=receipt['new_sha256'])
        with self.assertRaises(ValueError):
            doc.preview([{'op': 'execute'}], expected=doc.revision)

    def test_installed(self):
        self.addCleanup(r.provider.cache_clear)
        self.addCleanup(r.registry.cache_clear)
        r.provider.cache_clear()
        r.registry.cache_clear()
        entry = Mock()
        entry.name = 'abc'
        entry.load.return_value.return_value = r.Provider('test', 10, lambda d: {'size': len(d)}, {})
        with patch.object(r.metadata, 'entry_points', return_value=[entry]):
            doc = r.Resource('file.abc', b'hello')
            self.assertEqual(doc.observe()['graph'], {'size': 5})
            self.assertNotIn('preview', doc.capabilities()['actions'])
            with self.assertRaises(ValueError):
                doc.preview([{'op': 'write'}], expected=doc.revision)
            r.registry.cache_clear()
            entry.name = 'docx'
            with self.assertRaises(ValueError):
                r.registry()
