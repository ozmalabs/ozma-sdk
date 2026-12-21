# SPDX-License-Identifier: MIT
import importlib.util
import unittest
from io import BytesIO
from zipfile import ZipFile

from ozma_sdk.delta_word_patch import editable_runs, patch_docx

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def package(document, media=b'unchanged media'):
    out = BytesIO()
    with ZipFile(out, 'w') as z:
        z.writestr('word/document.xml', document)
        z.writestr('word/media/image.bin', media)
        z.writestr('word/styles.xml', b'<styles/>')
    return out.getvalue()


def contents(data):
    with ZipFile(BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


@unittest.skipUnless(importlib.util.find_spec('lxml'), 'optional XML support')
class WordPatch(unittest.TestCase):
    def test_patches_one_plain_run_and_preserves_other_parts(self):
        doc = (
            f'<w:document xmlns:w="{W}" xmlns:x="urn:keep"><w:body><w:p>'
            '<w:r><w:rPr><w:b/></w:rPr><w:t>before</w:t></w:r>'
            '<w:r><w:t>untouched</w:t></w:r></w:p></w:body></w:document>'
        ).encode()
        original = package(doc)
        tracked = contents(
            patch_docx(
                original, [{'paragraph': 0, 'run': 0, 'before': 'before', 'after': 'after'}], author='Editor'
            )
        )
        self.assertEqual(tracked['word/media/image.bin'], b'unchanged media')
        self.assertIn(b'w:delText', tracked['word/document.xml'])
        self.assertIn(b'w:ins', tracked['word/document.xml'])
        self.assertEqual(tracked['word/document.xml'].count(b'<w:b/>'), 2)
        assert editable_runs(original)[1] == {'paragraph': 0, 'run': 1, 'before': 'untouched'}
        result = contents(
            patch_docx(original, [{'paragraph': 0, 'run': 0, 'before': 'before', 'after': 'after'}])
        )
        assert result['word/media/image.bin'] == contents(original)['word/media/image.bin']
        assert result['word/styles.xml'] == b'<styles/>'
        assert b'urn:keep' in result['word/document.xml']
        assert b'<w:t>after</w:t>' in result['word/document.xml']
        assert b'untouched' in result['word/document.xml']

    def test_rejects_stale_ambiguous_and_tracked_targets(self):
        doc = f'<w:document xmlns:w="{W}"><w:body><w:p><w:ins><w:r><w:t>x</w:t></w:r></w:ins></w:p></w:body></w:document>'.encode()
        data = package(doc)
        assert editable_runs(data) == []
        edit = {'paragraph': 0, 'run': 0, 'before': 'x', 'after': 'y'}
        with self.assertRaises(ValueError):
            patch_docx(data, [edit])
        plain = package(
            f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>x</w:t></w:r></w:p></w:body></w:document>'.encode()
        )
        with self.assertRaises(ValueError):
            patch_docx(plain, [{**edit, 'before': 'stale'}])
        with self.assertRaises(ValueError):
            patch_docx(plain, [edit, edit])
