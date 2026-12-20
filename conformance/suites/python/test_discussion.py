# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.coauthor import _shift
from ozma_sdk.discussion import comment, reanchor, reply, resolve


class Discussion(unittest.TestCase):
    def test_comment_reply_and_resolution(self):
        state = {'text': 'hello world', 'threads': []}
        thread = comment(state, 'Alice', 0, 5, 'Needs review')
        self.assertEqual(thread['quote'], 'hello')
        self.assertEqual(thread['id'], 1)
        reply(state, 'Bob', 1, 'Agreed')
        self.assertEqual(thread['messages'][-1], {'author': 'Bob', 'body': 'Agreed'})
        resolve(state, 'Alice', 1, True)
        self.assertTrue(thread['resolved'])
        self.assertEqual(thread['resolved_by'], 'Alice')
        self.assertEqual(comment(state, 'Bob', 6, 11, 'Second')['id'], 2)

    def test_reanchor_and_detach_preserves_quote(self):
        state = {'text': 'abc def', 'threads': []}
        moved = comment(state, 'A', 4, 7, 'note')
        overlapped = comment(state, 'B', 1, 3, 'other')
        reanchor(state, {'start': 0, 'end': 0, 'after': 'X', 'size': 1}, _shift)
        self.assertEqual((moved['start'], moved['end']), (5, 8))
        self.assertEqual(moved['quote'], 'def')
        reanchor(state, {'start': 2, 'end': 4, 'after': ''}, _shift)
        self.assertTrue(overlapped['detached'])
        self.assertEqual(overlapped['quote'], 'bc')

    def test_validation(self):
        state = {'text': 'x', 'threads': []}
        with self.assertRaises(ValueError):
            comment(state, 'A', -1, 0, 'bad')
        with self.assertRaises(ValueError):
            reply(state, 'A', 1, 'missing')
        with self.assertRaises(ValueError):
            resolve(state, 'A', 1, 1)


if __name__ == '__main__':
    unittest.main()
