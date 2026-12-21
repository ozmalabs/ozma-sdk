# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.delta_docx import export_docx
from ozma_sdk.delta_sheet import Sheet
from ozma_sdk.delta_structure import create
from ozma_sdk.delta_structured import Structured
from ozma_sdk.delta_word import propose_word


class StructuredTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'doc'
        self.base = create('report', ['Budget'], [[['old', 'private'], ['2', '3']]])
        self.sheet = Sheet(self.base, self.base['blocks'][1]['id'])

        def authorize(resource, actor, action):
            return actor == 'reviewer' or (actor == 'editor' and action in ('read', 'edit'))

        def validate(s):
            return s['blocks'][1]['rows'][1][0]['text'].isdigit()

        self.doc = Structured(self.path, self.base, authorize=authorize, validate=validate)

    def test_detached_across_restart(self):
        self.base['blocks'][0]['text'] = 'tampered'
        self.doc.snapshot('editor')['blocks'].clear()
        reopened = Structured(self.path, self.base, authorize=self.doc.authorize, validate=self.doc.validate)
        self.assertEqual(reopened.snapshot('editor')['blocks'][0]['text'], 'Budget')
        with self.assertRaises(TypeError):
            reopened.disclose('reviewer', None)

    def test_atomic_and_stale(self):
        def propose(address, rows):
            return self.doc.propose('editor', 0, self.sheet.paste(address, rows))

        one = propose('A1', [['new']])
        independent = propose('A2', [['4', '5']])
        stale = propose('A1', [['stale']])
        with self.assertRaises(PermissionError):
            self.doc.review('editor', one, True)
        self.doc.review('reviewer', one, True)
        self.doc.review('reviewer', independent, True)
        with self.assertRaises(ValueError):
            self.doc.review('reviewer', stale, True)
        self.doc.review('reviewer', stale, False)
        key = self.sheet.target('A2')
        self.assertEqual(self.doc.disclose('reviewer', lambda actor, k: k == key), {key: '4'})
        self.assertEqual(self.doc.snapshot('editor')['revision'], 2)

    def test_rejection_preserves_siblings(self):
        ident = self.doc.propose('editor', 0, self.sheet.paste('A2', [['bad', 'other']]))
        with self.assertRaises(ValueError):
            self.doc.review('reviewer', ident, True)
        self.assertEqual(self.doc.snapshot('editor'), self.base)
        self.assertEqual(self.doc.reviews('reviewer')[0]['status'], 'pending')

    @unittest.skipUnless(importlib.util.find_spec('defusedxml'), 'optional DOCX reader')
    def test_word_is_a_proposal(self):
        base = create('brief', ['Title', 'Monday'], [])
        doc = Structured(self.path, base, authorize=lambda *_: True, validate=lambda s: True)
        data = export_docx(
            {
                'text': 'Title\nMonday',
                'changes': [
                    {
                        'status': 'pending',
                        'author': 'untrusted',
                        'start': 6,
                        'end': 12,
                        'before': 'Monday',
                        'after': 'Friday',
                    }
                ],
            }
        )
        ident = propose_word(doc, 'editor', base, data)
        self.assertEqual(doc.snapshot('editor'), base)
        self.assertEqual(doc.review('reviewer', ident, True)['author'], 'editor')
        result = doc.snapshot('editor')['blocks'][1]
        self.assertEqual(result['text'], 'Friday')
        self.assertEqual(result['id'], base['blocks'][1]['id'])
