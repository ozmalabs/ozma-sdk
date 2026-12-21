# SPDX-License-Identifier: MIT
import importlib.util
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from ozma_sdk.coauthor import Document
from ozma_sdk.delta_delivery import Delivery
from ozma_sdk.delta_docx import export_docx
from ozma_sdk.delta_docx_read import read_docx
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.delta_projection import Projection
from ozma_sdk.delta_replica import Replica
from ozma_sdk.delta_subscription import Subscription


class Collaboration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = Document(self.root / 'doc', 'Brief\nMeet on Monday.', tracking=True)
        self.user = self.doc.join('Alice')
        self.doc.edit(self.user, 0, 14, 20, 'Friday')
        self.state = self.doc.comment(self.user, 0, 6, 10, 'Confirm?')

    @unittest.skipUnless(importlib.util.find_spec('defusedxml'), 'optional safe XML')
    def test_office(self):
        data = export_docx(self.state, bold=[(0, 5)])
        review = read_docx(data)
        self.assertEqual(review['text'], self.state['text'])
        self.assertEqual(review['bold'], [(0, 5)])
        self.assertEqual({r['text'] for r in review['revisions']}, {'Monday', 'Friday'})
        comment = review['comments'][0]
        self.assertEqual((comment['start'], comment['end']), (6, 10))
        self.assertIn('Confirm?', comment['body'])
        if importlib.util.find_spec('docx'):
            import docx

            word = docx.Document(BytesIO(data))
            self.assertEqual(word.paragraphs[0].text, 'Brief')
            self.assertTrue(word.paragraphs[0].runs[0].bold)
            if hasattr(word, 'comments'):
                self.assertEqual(len(word.comments), 1)

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional signing')
    def test_disconnect_restart(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        ledger = Ledger(self.root / 'internal')
        self.doc.project(ledger)
        public = Ledger(self.root / 'public')
        Projection(
            ledger,
            public,
            policy='actions/1',
            scope='actions',
            allow=lambda r: {'action': r['ref']['action']},
        ).project()
        key = Ed25519PrivateKey.generate()
        stream = Subscription(public, 'actions', ['actions'], signer='host', private_key=key)

        def reopen():
            return Replica(self.root / 'receiver', 'actions', {'host': key.public_key()})

        now = [0]

        def worker():
            return Delivery(self.root / 'delivery', 'actions', clock=lambda: now[0])

        def fetch(receiver, limit):
            after = receiver.cursor()
            page = stream.page(after=after, limit=limit)
            receiver.ingest(page['events'], after=after)
            return len(page['events'])

        self.assertEqual(worker().tick(reopen(), fetch, limit=1), 1)

        def unavailable(*args):
            raise OSError('secret')

        with self.assertRaises(OSError):
            worker().tick(reopen(), unavailable)
        self.assertNotIn('secret', str(worker().status()))
        self.assertEqual(worker().tick(reopen(), fetch), 0)
        now[0] = 10**12
        self.assertEqual(worker().tick(reopen(), fetch), 1)
        rows = reopen().ledger.feed()
        self.assertEqual(rows, public.feed())
        self.assertNotIn('Alice', str(rows))
        self.assertNotIn('Monday', str(rows))

    @unittest.skipUnless(importlib.util.find_spec('defusedxml'), 'optional safe XML')
    def test_bad_revisions_and_anchors(self):
        for fragment in (
            '<w:ins w:id="1"/>',
            '<w:commentRangeEnd w:id="1"/>',
            '<w:ins w:id="1" w:author="a"><w:r/></w:ins>' * 2,
        ):
            out = BytesIO()
            with ZipFile(out, 'w') as archive:
                archive.writestr(
                    'word/document.xml',
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p>'
                    + fragment
                    + '</w:p></w:body></w:document>',
                )
            with self.assertRaises(ValueError):
                read_docx(out.getvalue())
        for invalid in ({'threads': [None]}, {'changes': [None]}, {'changes': [{'status': 'conflicted'}]}):
            with self.assertRaises(ValueError):
                export_docx({**self.state, **invalid})
