# SPDX-License-Identifier: MIT
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from ozma_sdk.ozma_delta import object_delta
from ozma_sdk.ozma_s3 import server
from ozma_sdk.ozmads_objects import EVENTUAL, STRONG, ObjectError, Objects


class ObjectViews(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'objects.db'
        self.now = 1_700_000_000_000_000_000
        self.db = Objects(self.path, clock=lambda: self.now)
        self.db.create('sample')

    def test_eventual_opt_in(self):
        self.db.create('slow', mode=EVENTUAL, lag_ms=5)
        self.db.put('slow', 'item', b'one')
        with self.assertRaisesRegex(ObjectError, 'ConsistencyUnavailable'):
            self.db.snapshot('slow')
        old = self.db.snapshot('slow', require=EVENTUAL)
        self.assertEqual(old.files(), [])
        self.now += 5000000
        current = self.db.snapshot('slow', require=EVENTUAL)
        self.assertEqual(object_delta(old, current)['changes'][0]['key'], 'item')
        self.assertEqual(current.manifest()['interfaces']['s3']['consistency'], EVENTUAL)
        with self.assertRaises(ValueError):
            object_delta(current, self.db.snapshot('sample'))

    def test_opaque_keys_and_history(self):
        for key in ['a', 'a/b', '../a', '/etc/a', 'a//b', '.git/config', 'é' * 512]:
            self.db.put('sample', key, key.encode())
        first = self.db.snapshot('sample')
        self.assertEqual(first, Objects(self.path).snapshot('sample'))
        paths = dict(first.files())
        self.assertEqual(len(paths), 7)
        self.assertIn('a/b', paths)
        self.assertNotIn('a', paths)
        for row in first.manifest()['objects']:
            self.assertNotIn('..', row['path'])
            self.assertEqual(paths[row['path']].read(0, 1024), row['key'].encode())
        self.db.put('sample', 'a', b'a')
        self.db.delete('sample', '/etc/a')
        second = self.db.snapshot('sample')
        delta = object_delta(first, second)
        self.assertEqual([row['key'] for row in delta['changes']], ['/etc/a', 'a'])
        self.assertIsNone(delta['changes'][0]['after'])
        with self.assertRaises(ValueError):
            object_delta(second, first)

    @unittest.skipUnless(os.environ.get('OZMA_TEST_FUSE') == '1' and shutil.which('git'), 'live Git/FUSE')
    def test_s3_to_fuse_git_sqlite(self):
        http = server(self.db)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(http.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)

        def request(method, body=None):
            with closing(HTTPConnection('127.0.0.1', http.server_port, timeout=5)) as conn:
                conn.request(method, '/sample/docs/item', body=body)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return response.read()

        def unmount(path, proc):
            if path.is_mount():
                subprocess.run(['fusermount', '-u', path], check=True)
            elif proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)

        bodies = (b'first\x00', b'new\xff')
        snapshots = []
        for n, body in enumerate(bodies):
            request('PUT', body)
            snapshots.append(self.db.snapshot('sample', require=STRONG))
            mount = self.root / str(n)
            mount.mkdir()
            proc = subprocess.Popen(
                [sys.executable, '-m', 'ozma_sdk.ozmafs_objects', self.path, 'sample', '--mount', mount]
            )
            self.addCleanup(unmount, mount, proc)
            for _ in range(100):
                if mount.is_mount() or proc.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertTrue(mount.is_mount())
        self.db.put('sample', 'docs/item', b'native')
        self.assertEqual(request('GET'), b'native')
        for n, expected in enumerate(bodies):
            mount = self.root / str(n)
            manifest = json.loads((mount / 'manifest.json').read_bytes())
            self.assertEqual(manifest, snapshots[n].manifest())
            path = manifest['objects'][0]['path']
            self.assertEqual(path, 'docs/item')
            self.assertEqual((mount / 'objects' / path).read_bytes(), expected)
            uri = (mount / 'objects.sqlite').as_uri() + '?mode=ro&immutable=1'
            with closing(sqlite3.connect(uri, uri=True)) as db:
                self.assertEqual(
                    db.execute('SELECT body FROM files WHERE path=?', (path,)).fetchone(), (expected,)
                )
            clone = self.root / f'clone{n}'
            subprocess.run(
                ['git', 'clone', '--quiet', '--no-local', mount / 'objects.git', clone], check=True
            )
            self.assertEqual((clone / path).read_bytes(), expected)
