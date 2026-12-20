# SPDX-License-Identifier: MIT
import errno
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from ozma_sdk.ozmafs import PinnedFile, namespace
from ozma_sdk.ozmafs_fuse import operations


class OzmaFS(unittest.TestCase):
    def test_lazy_range_and_failure(self):
        calls = []
        def read(offset, length):
            calls.append((offset, length))
            return b'abc'
        view = operations([('virtual', PinnedFile('p', 100, read))], object, OSError)
        self.assertEqual(view.getattr('/virtual')['st_size'], 100)
        self.assertEqual(view.read('/virtual', 10, 100, 0), b'')
        self.assertEqual(calls, [])
        self.assertEqual(view.read('/virtual', 10, 97, 0), b'abc')
        self.assertEqual(calls, [(97, 3)])
        with self.assertRaises(OSError) as short:
            view.read('/virtual', 4, 0, 0)
        self.assertEqual(short.exception.args[0], errno.EIO)

    def test_namespace(self):
        file = PinnedFile.from_bytes('p', b'')
        for names in [('a/b', 'a'), ('a', 'a/b'), ('a', 'a'), ('a/../b',), ('/abs',)]:
            with self.assertRaises(ValueError):
                namespace((name, file) for name in names)

    @unittest.skipUnless(os.environ.get('OZMA_TEST_FUSE') == '1', 'opt-in Linux FUSE integration')
    def test_mixed_mount(self):
        script = Path(__file__).resolve().parents[3] / 'examples/ozmafs/mount.py'
        with tempfile.TemporaryDirectory() as directory:
            mount = Path(directory)
            proc = subprocess.Popen([sys.executable, script, mount, '--views'])
            try:
                for _ in range(100):
                    if mount.is_mount() or proc.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertTrue(mount.is_mount())
                self.assertEqual((mount / 'README.txt').read_bytes(), b'OzmaFS provider demo\n')
                self.assertEqual((mount / 'items/1.txt').read_bytes(), b'alpha\n')
                self.assertEqual((mount / 'items/2.txt').read_bytes(), b'beta\n')
                uri = (mount / 'snapshot.sqlite').as_uri() + '?mode=ro&immutable=1'
                db = sqlite3.connect(uri, uri=True)
                try:
                    self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                    rows = db.execute('SELECT path, body FROM files').fetchall()
                    self.assertEqual(len(rows), 4)
                finally:
                    db.close()
                with tempfile.TemporaryDirectory() as output:
                    subprocess.run(['git', 'clone', '--no-local', mount / 'snapshot.git', output], check=True)
                    for name, body in rows:
                        self.assertEqual((mount / name).read_bytes(), body)
                        self.assertEqual((Path(output) / name).read_bytes(), body)
                with (mount / 'computed/ramp.bin').open('rb') as stream:
                    stream.seek(65534)
                    self.assertEqual(stream.read(4), bytes([254, 255, 0, 1]))
                with self.assertRaises(OSError) as error:
                    (mount / 'items/1.txt').write_bytes(b'changed')
                self.assertEqual(error.exception.errno, errno.EROFS)
            finally:
                if mount.is_mount():
                    subprocess.run(['fusermount', '-u', mount], check=True)
                elif proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=5)
