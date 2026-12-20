# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.text_edits import rebase, shift


class TextEdits(unittest.TestCase):
    def test_shift(self):
        self.assertEqual(shift(2, 4, 5, 5, 3), (2, 4))
        self.assertEqual(shift(7, 8, 5, 5, 3), (10, 11))
        self.assertIsNone(shift(5, 5, 5, 5, 3))
        self.assertIsNone(shift(4, 6, 5, 5, 1))

    def test_rebase_unicode_and_history_order(self):
        # Revision 2 was applied after revision 1; each stored offset is in its
        # then-current document, and the history list need not be ordered.
        state = {
            'text': '🌱aXb!',
            'revision': 2,
            'changes': [
                {'applied_revision': 2, 'start': 4, 'end': 4, 'before': '', 'after': '!'},
                {'applied_revision': 1, 'start': 2, 'end': 2, 'before': '', 'after': 'X'},
            ],
        }
        self.assertEqual(rebase(state, 0, 1, 2, 'a', shift), (1, 2))

    def test_overlap_and_target_and_invalid_history(self):
        state = {
            'text': 'aXc',
            'revision': 1,
            'changes': [
                {'applied_revision': 1, 'start': 1, 'end': 2, 'before': 'b', 'after': 'X'},
            ],
        }
        with self.assertRaises(ValueError):
            rebase(state, 0, 0, 2, 'ab', shift)
        with self.assertRaises(ValueError):
            rebase(state, 0, 0, 1, 'z', shift)
        bad = {
            'text': 'aXc',
            'revision': 1,
            'changes': [
                {'applied_revision': 1, 'start': 99, 'end': 100, 'before': 'b', 'after': 'X'},
            ],
        }
        with self.assertRaises(ValueError):
            rebase(bad, 0, 0, 1, 'a', shift)

    def test_stale_and_same_caret(self):
        state = {
            'text': 'aX',
            'revision': 1,
            'changes': [
                {'applied_revision': 1, 'start': 1, 'end': 1, 'before': '', 'after': 'X'},
            ],
        }
        with self.assertRaises(ValueError):
            rebase(state, 0, 1, 1, '', shift)
        self.assertEqual(rebase(state, 0, 0, 0, '', shift), (0, 0))
        with self.assertRaises(ValueError):
            rebase({**state, 'changes': []}, 0, 0, 0, '', shift)


if __name__ == '__main__':
    unittest.main()
