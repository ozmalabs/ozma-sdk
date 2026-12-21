# SPDX-License-Identifier: MIT
import unittest
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from ozma_sdk.delta_docx import export_docx

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def q(name):
    return f'{{{W}}}{name}'


class DeltaDocxTests(unittest.TestCase):
    def package(self, state, **kwargs):
        with ZipFile(BytesIO(export_docx(state, **kwargs))) as z:
            return {
                name: ET.fromstring(z.read(name)) for name in z.namelist() if name.endswith(('.xml', '.rels'))
            }

    def test_native_changes_comments_bold_and_package_links(self):
        state = {
            'text': 'hello world',
            'changes': [
                {
                    'id': 7,
                    'author': 'Ada',
                    'status': 'pending',
                    'start': 6,
                    'end': 11,
                    'before': 'world',
                    'after': 'earth',
                }
            ],
            'threads': [
                {
                    'author': 'Lin',
                    'start': 0,
                    'end': 5,
                    'messages': [{'author': 'Lin', 'body': 'first'}, {'author': 'Ada', 'body': 'reply'}],
                }
            ],
        }
        files = self.package(state, bold=((0, 5),))
        doc = files['word/document.xml']
        self.assertEqual(len(doc.findall('.//' + q('ins'))), 1)
        self.assertEqual(len(doc.findall('.//' + q('del'))), 1)
        self.assertEqual(doc.find('.//' + q('delText')).text, 'world')
        self.assertEqual(doc.find('.//' + q('ins')).get(q('author')), 'Ada')
        self.assertEqual(len(doc.findall('.//' + q('commentRangeStart'))), 1)
        self.assertEqual(len(files['word/comments.xml'].findall('.//' + q('comment'))), 1)
        self.assertEqual(len(files['word/comments.xml'].findall('.//' + q('t'))), 2)
        self.assertIsNotNone(files['word/settings.xml'].find('.//' + q('trackRevisions')))
        self.assertTrue(any(x.get('Target') == 'comments.xml' for x in files['word/_rels/document.xml.rels']))
        self.assertIsNotNone(doc.find('.//' + q('b')))

    def test_rejects_invalid_and_overlapping_anchors(self):
        base = {'text': 'abcd', 'changes': [], 'threads': []}
        bad = dict(
            base,
            text='a\nb',
            changes=[{'status': 'pending', 'start': 0, 'end': 3, 'before': 'a\nb', 'after': 'c'}],
        )
        with self.assertRaises(ValueError):
            export_docx(bad)
        bad = dict(base, threads=[{'start': 0, 'end': 9, 'messages': [{'author': 'a', 'body': 'b'}]}])
        with self.assertRaises(ValueError):
            export_docx(bad)
        bad = dict(
            base,
            changes=[
                {'status': 'pending', 'start': 0, 'end': 2, 'before': 'ab', 'after': 'x'},
                {'status': 'pending', 'start': 1, 'end': 3, 'before': 'bc', 'after': 'y'},
            ],
        )
        with self.assertRaises(ValueError):
            export_docx(bad)
        bad = dict(base, changes=[{'status': 'pending', 'start': 0, 'end': 1, 'before': 'z', 'after': 'x'}])
        with self.assertRaises(ValueError):
            export_docx(bad)


if __name__ == '__main__':
    unittest.main()
