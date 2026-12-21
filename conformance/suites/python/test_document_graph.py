# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.document_graph import graph


class DocumentGraph(unittest.TestCase):
    def test_unique_moved_paragraph_keeps_identity(self):
        before = graph('a.md', b'Alpha\n\nUnique\n')
        after = graph('b.markdown', b'Unique\n\nAlpha\n', previous=before)
        self.assertEqual(after['nodes'][0]['id'], before['nodes'][1]['id'])
        self.assertEqual(after['nodes'][1]['id'], before['nodes'][0]['id'])
        self.assertEqual(after['nodes'][0]['locator'], {'index': 0})

    def test_duplicate_text_is_ambiguous_and_gets_new_ids(self):
        before = graph('a.md', b'Same\n\nSame\n')
        after = graph('a.md', b'Same\n\nSame\n', previous=before)
        self.assertTrue({n['id'] for n in before['nodes']}.isdisjoint(n['id'] for n in after['nodes']))
        self.assertEqual(len(after['metadata']['ambiguities']), 2)


if __name__ == '__main__':
    unittest.main()
