import tempfile
import unittest
from pathlib import Path

from ozma_sdk.object_copies import views


class ObjectCopyTests(unittest.TestCase):
    def test_private_bucket_working_copies(self):
        base = {'a/one': b'initial', 'two': b'\x00bytes'}
        expected = {'a/one': b'edited', 'two': b'\x00bytes'}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            codecs = views()
            self.assertEqual(set(codecs), {'files', 'git', 'sqlite'})
            self.assertEqual(
                {key: codec.filename for key, codec in codecs.items()},
                {'files': 'files', 'git': 'git', 'sqlite': 'objects.sqlite'},
            )
            for key, codec in codecs.items():
                with self.subTest(view=key):
                    path = root / codec.filename
                    metadata = codec.export(path, base)
                    self.assertIsInstance(metadata, dict)
                    if key == 'files':
                        (path / 'a/one').write_bytes(b'edited')
                    elif key == 'sqlite':
                        import sqlite3

                        db = sqlite3.connect(path)
                        db.execute('UPDATE files SET body=? WHERE path=?', (b'edited', 'a/one'))
                        db.commit()
                        db.close()
                    else:
                        import subprocess

                        subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=path, check=True)
                        subprocess.run(['git', 'config', 'user.email', 'test@invalid'], cwd=path, check=True)
                        (path / 'a/one').write_bytes(b'edited')
                        subprocess.run(['git', 'add', '--', 'a/one'], cwd=path, check=True)
                        subprocess.run(
                            ['git', 'commit', '-m', 'edit'], cwd=path, check=True, capture_output=True
                        )
                    self.assertEqual(codec.read(path, base, metadata), expected)

    def test_rejects_files_membership_and_symlink(self):
        codec = views()['files']
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'files'
            metadata = codec.export(path, {'x': b'x'})
            (path / 'x').unlink()
            (path / 'x').symlink_to(Path(temporary) / 'target')
            with self.assertRaises(ValueError):
                codec.read(path, {'x': b'x'}, metadata)


if __name__ == '__main__':
    unittest.main()
