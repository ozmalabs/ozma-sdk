# SPDX-License-Identifier: MIT
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from ozma_sdk import change_ir, inventory_git
from ozma_sdk import inventory as app
from ozma_sdk import inventory_store as store

SEED = Path(__file__).resolve().parents[3] / 'examples/inventory/seed.json'


def edit(path, **fields):
    row = json.loads(path.read_bytes())
    path.write_text(json.dumps(dict(row, **fields)))


@unittest.skipUnless(shutil.which('git'), 'requires Git')
class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'inventory #1'
        app.init(self.root, json.loads(SEED.read_bytes()))
        self.path = self.root / 'authority.db'
        self.work = app.checkout(self.root, 'a')
        self.file = self.work / 'files/devices/1.json'

    def sql(self, work, statement):
        with closing(sqlite3.connect(work / 'inventory.sqlite')) as db, db:
            db.execute(statement)

    def test_previous_inventory_checkout(self):
        manifest = self.work.parent / 'manifest.json'
        data = json.loads(manifest.read_bytes())
        for view in data.pop('views').values():
            data.update(view['metadata'])
        manifest.write_text(json.dumps(data))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DROP TABLE authority')
        edit(self.file, limit=63)
        result = app.candidate(self.root, ['a:git', 'a:files', 'a:sqlite'], publish=True)
        self.assertEqual(result['state']['devices'][0]['limit'], 63)

    def test_three_writers(self):
        b, c = [app.checkout(self.root, label) for label in ('b', 'c')]
        views = ['a:files', 'b:sqlite', 'c:git']
        self.assertEqual(app.candidate(self.root, views, publish=True)['generation'], 0)
        edit(self.file, name='Ceiling Fan')
        self.sql(b, 'UPDATE devices SET "limit"=70 WHERE id=1')
        edit(c / 'git/devices/1.json', location_id=2)
        inventory_git._git(c / 'git', 'commit', '-am', 'Move fan')
        preview = app.candidate(self.root, views)
        self.assertEqual(store.current(self.path)[0], 0)
        result = app.candidate(self.root, views, publish=True, expected=preview['candidate'])
        self.assertEqual(result['generation'], 1)
        self.assertEqual(
            result['state']['devices'][0], {'name': 'Ceiling Fan', 'limit': 70, 'location_id': 2, 'id': 1}
        )
        with closing(sqlite3.connect(self.path)) as db:
            (raw,) = db.execute('SELECT state FROM snapshots WHERE generation=1').fetchone()
            self.assertEqual(json.loads(raw)['devices'][0]['calibration'], 'private-offset-a')
        history = json.loads(json.dumps(app.history(self.root)))
        change_ir.validate(history)
        self.assertEqual(history['changes']['1']['parents'], ['0'])
        self.assertNotIn('private-offset', json.dumps(history))
        history['native']['revisions'][0]['state']['devices'][0]['calibration'] = 'leak'
        with self.assertRaises(ValueError):
            change_ir.validate(history)
        for generation, limit in [(0, 60), (1, 70)]:
            files = dict(app.pinned_views(self.root, generation))
            db_file = files['inventory.sqlite']
            data = db_file.read(0, db_file.size)
            self.assertNotIn(b'private-offset', data)
            with closing(sqlite3.connect(':memory:')) as db:
                db.deserialize(data)
                self.assertEqual(db.execute('SELECT "limit" FROM devices WHERE id=1').fetchone(), (limit,))

    def test_conflict_invariant_and_stale_preview(self):
        edit(self.file, limit=61)
        preview = app.candidate(self.root, ['a:files'])
        self.sql(self.work, 'UPDATE devices SET "limit"=62 WHERE id=1')
        with self.assertRaisesRegex(ValueError, 'competing'):
            app.candidate(self.root, ['a:files', 'a:sqlite'], publish=True)
        edit(self.file, limit=60, name='Shared')
        self.sql(self.work, "UPDATE devices SET name='Shared' WHERE id=2")
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            app.candidate(self.root, ['a:files', 'a:sqlite'], publish=True)
        with self.assertRaisesRegex(ValueError, 'candidate changed'):
            app.candidate(self.root, ['a:files'], publish=True, expected=preview['candidate'])
        self.assertEqual(store.current(self.path)[0], 0)

    @unittest.skipUnless(os.environ.get('OZMA_TEST_FUSE') == '1', 'opt-in Linux FUSE integration')
    def test_mounted_generations(self):
        def unmount(path, proc):
            if path.is_mount():
                subprocess.run(['fusermount', '-u', path], check=True)
            elif proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)

        for n in range(2):
            if n:
                edit(self.file, limit=70)
                app.candidate(self.root, ['a:files'], publish=True)
            path = self.root.parent / str(n)
            path.mkdir()
            proc = subprocess.Popen(
                [sys.executable, '-m', 'ozma_sdk.inventory', self.root, 'mount', path, '--generation', str(n)]
            )
            self.addCleanup(unmount, path, proc)
            for _ in range(100):
                if path.is_mount() or proc.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertTrue(path.is_mount())
        for n, limit in enumerate((60, 70)):
            path = self.root.parent / str(n)
            uri = (path / 'inventory.sqlite').as_uri() + '?mode=ro&immutable=1'
            with closing(sqlite3.connect(uri, uri=True)) as db:
                self.assertEqual(db.execute('SELECT "limit" FROM devices WHERE id=1').fetchone(), (limit,))
            clone = self.root.parent / f'clone{n}'
            subprocess.run(
                ['git', 'clone', '--quiet', '--no-local', path / 'inventory.git', clone], check=True
            )
            data = (path / 'devices/1.json').read_bytes()
            self.assertEqual(data, (clone / 'devices/1.json').read_bytes())
            self.assertEqual(json.loads(data)['limit'], limit)

    def test_wrong_path_and_schema(self):
        edit(self.file, id=2)
        edit(self.file.with_name('2.json'), id=1)
        with self.assertRaises(ValueError):
            app.collect(self.root, ['a:files'])
        self.sql(self.work, 'ALTER TABLE devices ADD COLUMN derived AS (id+1)')
        with self.assertRaises(ValueError):
            app.collect(self.root, ['a:sqlite'])
