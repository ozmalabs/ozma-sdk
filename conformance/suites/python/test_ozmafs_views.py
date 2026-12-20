# SPDX-License-Identifier: MIT
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest

from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozmafs_views import git_repository, sqlite_file


class Views(unittest.TestCase):
    files = [('nested/a"b\n\\é', PinnedFile.from_bytes('row:2', b'\x00\xff\r\n')),
             ('empty', PinnedFile.from_bytes('row:1', b''))]

    def test_sqlite(self):
        image = sqlite_file(self.files)
        db = sqlite3.connect(':memory:')
        try:
            db.deserialize(image.read(0, image.size))
            self.assertEqual(db.execute('SELECT path, point, body FROM files ORDER BY path').fetchall(),
                             [(name, item.point, item.read(0, item.size)) for name, item in sorted(self.files)])
        finally:
            db.close()

    @unittest.skipUnless(shutil.which('git'), 'requires Git')
    def test_git(self):
        with tempfile.TemporaryDirectory() as root:
            for name, item in git_repository(self.files):
                path = Path(root) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(item.read(0, item.size))
            for name, item in self.files:
                body = subprocess.check_output(['git', '-C', root, 'cat-file', 'blob', 'HEAD:' + name])
                self.assertEqual(body, item.read(0, item.size))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            git_repository([('.git/config', self.files[0][1])])
        for project in (git_repository, sqlite_file):
            with self.assertRaises(ValueError):
                project([('large', PinnedFile('big', 64 * 1024**2 + 1, self.fail))])
