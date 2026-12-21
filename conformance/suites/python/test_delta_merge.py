# SPDX-License-Identifier: MIT
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.coauthor import Conflict
from ozma_sdk.delta_blocks import rearrange
from ozma_sdk.delta_merge import rebase_blocks
from ozma_sdk.delta_structure import create
from ozma_sdk.delta_structured import Structured


class DeltaMerge(unittest.TestCase):
    def setUp(self):
        self.base = create('resource', ['A', 'B', 'C'], [])
        self.a, self.b, self.c = [block['id'] for block in self.base['blocks']]

    def test_rebases_disjoint_structure_and_independent_text(self):
        current = rearrange(self.base, [{'op': 'move', 'id': self.c, 'before': self.b}])
        current['blocks'][2]['text'] = 'B edited'
        result = rebase_blocks(self.base, current, [{'op': 'delete', 'id': self.a}])
        self.assertEqual([block['id'] for block in result['blocks']], [self.c, self.b])
        self.assertEqual(result['blocks'][1]['text'], 'B edited')

    def test_conflicts_on_changed_target_anchor_or_resource(self):
        edits = [
            (
                rearrange(self.base, [{'op': 'move', 'id': self.a, 'before': self.c}]),
                [{'op': 'delete', 'id': self.a}],
            ),
            (
                rearrange(self.base, [{'op': 'move', 'id': self.c, 'before': self.b}]),
                [{'op': 'insert', 'block': {'id': 'x', 'kind': 'paragraph', 'text': 'X'}, 'before': self.b}],
            ),
        ]
        for current, operations in edits:
            with self.subTest(operations=operations), self.assertRaises(Conflict):
                rebase_blocks(self.base, current, operations)
        other = create('other', ['A', 'B', 'C'], [])
        with self.assertRaises(Conflict):
            rebase_blocks(self.base, other, [{'op': 'delete', 'id': self.a}])

    def test_changed_move_target_conflicts(self):
        current = create('resource', ['A', 'B', 'C'], [])
        current['blocks'][0]['id'] = self.a
        current['blocks'][1]['id'] = self.b
        current['blocks'][2]['id'] = self.c
        current['blocks'][2]['text'] = 'C edited'
        with self.assertRaises(Conflict):
            rebase_blocks(self.base, current, [{'op': 'move', 'id': self.c, 'before': self.a}])

    def test_review_after_restart(self):
        with TemporaryDirectory() as tmp:

            def reopen():
                return Structured(
                    Path(tmp) / 'db', self.base, authorize=lambda *_: True, validate=lambda _: True
                )

            def insert(text, before):
                return reopen().propose_blocks(
                    text,
                    0,
                    [
                        {
                            'op': 'insert',
                            'block': create('resource', [text], [])['blocks'][0],
                            'before': before,
                        }
                    ],
                )

            first = insert('first', self.a)
            last = insert('last', None)
            clash = insert('clash', None)
            reopen().review('owner', first, True)
            reopen().review('owner', last, True)
            with self.assertRaises(Conflict):
                reopen().review('owner', clash, True)
            self.assertEqual(
                [b['text'] for b in reopen().snapshot('owner')['blocks']], ['first', 'A', 'B', 'C', 'last']
            )


if __name__ == '__main__':
    unittest.main()
