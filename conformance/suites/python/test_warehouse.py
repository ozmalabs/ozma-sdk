# SPDX-License-Identifier: MIT
import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from ozma_sdk.ozma_s3 import server
from ozma_sdk.ozmads_objects import EVENTUAL, ObjectError, Objects
from ozma_sdk.warehouse import Query, Table, Warehouse


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.objects = Objects(self.root / 'objects.db')
        self.objects.create('raw')
        self.objects.create('output')
        self.data = b'[{"region":1,"amount":2},{"region":1,"amount":4},{"region":2,"amount":3}]'
        self.objects.put('raw', 'sales', self.data)
        self.snapshot = self.objects.snapshot('raw')
        self.wh = Warehouse(
            {
                'sales': Table.json_records(self.snapshot, 'sales', ('region', 'amount')),
                'regions': Table('catalog:v1', ('id', 'name'), ((1, 'North'), (2, 'South'))),
            }
        )
        self.queries = {
            'ranked': Query(
                ('totals',),
                'SELECT name, revenue, rank() OVER (ORDER BY revenue DESC) AS position FROM totals ORDER BY position',
            ),
            'totals': Query(
                ('regions', 'sales'),
                'SELECT name,sum(amount)*:rate AS revenue FROM sales JOIN regions ON region=id GROUP BY name',
                {'rate': 2},
            ),
        }

    def test_composition_time_travel_and_publish(self):
        self.objects.put('raw', 'sales', b'[]')
        historical = self.objects.snapshot('raw', at=self.snapshot.frontier)
        self.assertEqual(historical, self.snapshot)
        branch = self.wh.fork(
            sales=Table.json_records(self.objects.snapshot('raw'), 'sales', ('region', 'amount'))
        )
        with ThreadPoolExecutor(2) as pool:
            initial, updated = pool.map(
                lambda wh: wh.run(self.queries, outputs=['ranked']), [self.wh, branch]
            )
        self.assertEqual(initial.tables['ranked'].rows, (('North', 12, 1), ('South', 6, 2)))
        self.assertEqual(updated.tables['ranked'].rows, ())
        self.assertIs(branch.tables['regions'], self.wh.tables['regions'])
        self.assertNotEqual(initial.manifest['id'], updated.manifest['id'])
        self.assertEqual(set(initial.manifest['sources']), {'regions', 'sales'})
        self.assertEqual(set(initial.tables), {'ranked'})
        prefix, head = initial.publish(self.objects, 'output', expected=0)
        self.assertEqual(len(self.objects.snapshot('output', at=head).entries), 4)
        with self.assertRaises(ObjectError):
            self.objects.snapshot('output', at=head - 1)
        with self.assertRaises(ObjectError):
            updated.publish(self.objects, 'output', expected=0)
        body = self.objects.get('output', prefix + 'reports.sqlite')['body']
        with closing(sqlite3.connect(':memory:')) as db:
            db.deserialize(body)
            self.assertEqual(
                db.execute('SELECT * FROM ranked ORDER BY position').fetchall(),
                list(initial.tables['ranked'].rows),
            )
        self.assertEqual(
            json.loads(self.objects.get('output', prefix + 'manifest.json')['body']), initial.manifest
        )

    def test_relations_and_limits(self):
        for query in [
            Query(('missing',), 'SELECT 1 AS x'),
            Query(('bad',), 'SELECT 1 AS x'),
            Query(('regions',), 'SELECT * FROM sales'),
            Query(('regions',), 'DELETE FROM regions'),
        ]:
            with self.assertRaises(ValueError):
                self.wh.run({'bad': query})
        with self.assertRaises(ValueError):
            Warehouse(self.wh.tables, max_rows=1).run(self.queries)
        self.objects.create('slow', mode=EVENTUAL, lag_ms=200)
        with self.assertRaises(ObjectError):
            self.wh.run(self.queries).publish(self.objects, 'slow', expected=0)

    def s3(self, method, path, body=None):
        with server(self.objects) as http:
            thread = threading.Thread(target=http.handle_request)
            thread.start()
            try:
                with closing(HTTPConnection('127.0.0.1', http.server_port, timeout=5)) as client:
                    client.request(method, path, body=body)
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    return response.read()
            finally:
                thread.join(timeout=5)

    def test_s3_report_and_atomic_failure(self):
        report = self.wh.run(self.queries)
        prefix, head = report.publish(self.objects, 'output', expected=0)
        self.assertEqual(
            self.s3('GET', '/output/' + prefix + 'csv/ranked.csv'),
            b'name,revenue,position\nNorth,12,1\nSouth,6,2\n',
        )
        with self.assertRaises(ObjectError):
            self.objects.put_batch(
                'output', {'a': (b'one', 'text/plain'), 'b': (None, 'text/plain')}, expected=head
            )
        self.assertEqual(self.objects.snapshot('output').frontier, head)

    @unittest.skipUnless(shutil.which('git'), 'requires git')
    def test_session_reconciliation(self):
        from ozma_sdk.object_sessions import BucketSessions

        root = self.root / 'sessions #1'
        for key in ['a', 'b', 'c']:
            self.objects.put('raw', key, b'old', 'text/plain')
        sessions = BucketSessions(self.objects, 'raw')
        sessions.init(root)
        work = sessions.checkout(root, 'alice')
        (work / 'files/a').write_bytes(b'files')
        (work / 'git/b').write_bytes(b'git')
        subprocess.run(
            [
                'git',
                '-C',
                work / 'git',
                '-c',
                'user.name=Example',
                '-c',
                'user.email=example@example.org',
                '-c',
                'commit.gpgsign=false',
                'commit',
                '-qam',
                'B',
            ],
            check=True,
        )
        with closing(sqlite3.connect(work / 'objects.sqlite')) as db, db:
            db.execute('UPDATE files SET body=? WHERE path=?', (b'sqlite', 'c'))
        choices = ['alice:files', 'alice:git', 'alice:sqlite']
        old = sessions.candidate(root, choices)
        self.s3('PUT', '/raw/other', b'S3')
        with self.assertRaisesRegex(ValueError, 'candidate changed'):
            sessions.candidate(root, choices, publish=True, expected=old['candidate'])
        review = sessions.candidate(root, choices)
        sessions.candidate(root, choices, publish=True, expected=review['candidate'])
        for key in ['a', 'b', 'c', 'other']:
            self.assertEqual(
                self.objects.get('raw', key)['body'],
                {'a': b'files', 'b': b'git', 'c': b'sqlite', 'other': b'S3'}[key],
            )
        self.assertEqual(self.objects.get('raw', 'a')['content_type'], 'text/plain')
        self.assertEqual(self.s3('GET', '/raw/b'), b'git')
        self.s3('PUT', '/raw/c', b'new')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            sessions.candidate(root, choices, publish=True)

    @unittest.skipUnless(shutil.which('git'), 'requires git')
    def test_invalid_working_copy(self):
        from ozma_sdk.object_sessions import BucketSessions

        sessions = BucketSessions(self.objects, 'raw')
        root = self.root / 'sessions'
        sessions.init(root)
        work = sessions.checkout(root, 'test')
        with closing(sqlite3.connect(work / 'objects.sqlite')) as db:
            db.execute('CREATE TABLE unexpected(value)')
        with self.assertRaises(ValueError):
            sessions.collect(root, ['test:sqlite'])
        file = work / 'git/sales'
        file.unlink()
        file.symlink_to('elsewhere')
        subprocess.run(
            [
                'git',
                '-C',
                work / 'git',
                '-c',
                'user.name=Example',
                '-c',
                'user.email=example@example.org',
                '-c',
                'commit.gpgsign=false',
                'commit',
                '-qam',
                'link',
            ],
            check=True,
        )
        with self.assertRaises(ValueError):
            sessions.collect(root, ['test:git'])
