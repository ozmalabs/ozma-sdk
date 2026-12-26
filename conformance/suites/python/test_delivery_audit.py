# SPDX-License-Identifier: MIT
"""Delivery audit ordering and contention without sockets or accounts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ozma_sdk.delivery import DDL, Handler, connect


class AuditTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = connect(self.root)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(DDL)
        self.server = SimpleNamespace(audit_lock=threading.Lock())

    def handler(self, db):
        request = object.__new__(Handler)
        request.server = self.server
        request.db = db
        request.user, request.app, request.op, request.pin = 'fixture', 'a', 'read', 'p'
        return request

    def test_burst_behind_writer(self):
        # Coordinate on actual SQLite entry, not thread scheduling or disk speed.
        entered = threading.Event()
        attempts = []

        def trace(sql):
            if sql.startswith('INSERT INTO events'):
                attempts.append(sql)
                entered.set()

        def record(i):
            with closing(connect(self.root)) as db:
                db.set_trace_callback(trace)
                request = self.handler(db)
                request.app = str(i)
                request._audit(200)

        self.db.execute('BEGIN IMMEDIATE')
        with ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(record, i) for i in range(8)]
            try:
                self.assertTrue(entered.wait(2))
                self.assertTrue(self.server.audit_lock.locked())
                self.assertEqual(len(attempts), 1)
            finally:
                self.db.commit()
            for job in jobs:
                job.result()
        self.assertEqual(len(attempts), 8)
        self.assertEqual(self.db.execute(
            'SELECT name,app,operation,outcome,pin FROM events ORDER BY app'
        ).fetchall(), [('fixture', str(i), 'read', 200, 'p') for i in range(8)])

    def test_transaction_and_retention(self):
        self.db.executemany('INSERT INTO events(id) VALUES(?)', [(1,), (241,), (10239,)])
        self.db.execute('BEGIN IMMEDIATE')
        with self.server.audit_lock:
            self.handler(self.db)._audit(409)
        self.assertEqual(self.db.execute('SELECT min(id),max(id) FROM events').fetchone(), (241, 10240))
        self.db.rollback()
        self.assertEqual(self.db.execute('SELECT min(id),max(id) FROM events').fetchone(), (1, 10239))

    def test_deadline_and_errors_precede_response(self):
        request = self.handler(self.db)
        request.send_response = lambda status: self.fail('sent before audit')
        self.db.execute('PRAGMA busy_timeout=100')
        with self.server.audit_lock, self.assertRaisesRegex(sqlite3.OperationalError, 'audit writer timeout'):
            request.reply(200, b'')
        with closing(connect(self.root)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            start = time.monotonic()
            with self.assertRaises(sqlite3.OperationalError) as caught:
                request.reply(200, b'')
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(self.db.execute('PRAGMA busy_timeout').fetchone(), (100,))
        self.assertFalse(self.server.audit_lock.locked())
        self.assertEqual(self.db.execute('SELECT count(*) FROM events').fetchone(), (0,))
        self.db.execute('DROP TABLE events')
        with self.assertRaisesRegex(sqlite3.OperationalError, 'no such table'):
            request.reply(200, b'')

    def test_queue_and_pruning_share_busy_budget(self):
        self.db.execute('INSERT INTO events(id) VALUES(1023)')
        statements = []
        self.db.set_trace_callback(statements.append)
        with patch('ozma_sdk.delivery.time.monotonic', side_effect=[10, 12, 12.75]):
            self.handler(self.db)._audit(200)
        self.assertEqual([s for s in statements if s.startswith('PRAGMA busy_timeout=')], [
            'PRAGMA busy_timeout=1000', 'PRAGMA busy_timeout=250', 'PRAGMA busy_timeout=3000',
        ])
