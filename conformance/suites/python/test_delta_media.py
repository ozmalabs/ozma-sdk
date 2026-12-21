# SPDX-License-Identifier: MIT
import hashlib
import unittest
from io import BytesIO
from zipfile import ZipFile

from ozma_sdk.delta_media import media, media_resource, replace_media

PNG = b'\x89PNG\r\n\x1a\nfixture'
JPEG = b'\xff\xd8\xfffixture\xff\xd9'


def package(parts):
    out = BytesIO()
    with ZipFile(out, 'w') as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return out.getvalue()


class DeltaMediaTests(unittest.TestCase):
    def test_content_digests_and_conditional_replacement_preserve_parts(self):
        original = package({'word/media/image1.png': PNG, 'word/document.xml': b'<doc/>', 'custom.bin': b'x'})
        digest = hashlib.sha256(PNG).hexdigest()
        self.assertEqual(media(original), {'word/media/image1.png': digest})
        updated = replace_media(original, 'word/media/image1.png', digest, b'\x89PNG\r\n\x1a\nnew')
        with ZipFile(BytesIO(updated)) as archive:
            self.assertEqual(archive.read('word/media/image1.png'), b'\x89PNG\r\n\x1a\nnew')
            self.assertEqual(archive.read('word/document.xml'), b'<doc/>')
            self.assertEqual(archive.read('custom.bin'), b'x')

    def test_rejects_invalid_type_digest_signed_and_ambiguous_archives(self):
        data = package({'word/media/photo.jpg': JPEG})
        with self.assertRaises(ValueError):
            replace_media(data, 'word/media/photo.jpg', '0' * 64, PNG)
        with self.assertRaises(ValueError):
            replace_media(data, 'word/media/photo.jpg', hashlib.sha256(JPEG).hexdigest(), PNG)
        with self.assertRaises(ValueError):
            media(package({'_xmlsignatures/sig1.xml': b'signature'}))
        duplicate = BytesIO()
        with ZipFile(duplicate, 'w') as archive:
            archive.writestr('word/media/a.png', PNG)
            with self.assertWarns(UserWarning):
                archive.writestr('word/media/a.png', PNG)
        with self.assertRaises(ValueError):
            media(duplicate.getvalue())
        with self.assertRaises(ValueError):
            replace_media(
                package({'word/media/a.png': PNG}), '../a.png', hashlib.sha256(PNG).hexdigest(), PNG
            )

    def test_resource_identity(self):
        self.assertEqual(
            media_resource('org', 'doc', 'word/media/a.png'), media_resource('org', 'doc', 'word/media/a.png')
        )
        self.assertNotEqual(
            media_resource('org', 'doc', 'word/media/a.png'), media_resource('org', 'doc', 'word/media/b.png')
        )


if __name__ == '__main__':
    unittest.main()
