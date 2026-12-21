# SPDX-License-Identifier: MIT
"""Transactional import of signed OzmaDelta ledger event pages."""

import json
import sqlite3
from contextlib import closing

from .delta_events import verify_event
from .delta_ledger import Ledger


def _page_json(points):
    return json.dumps(points, separators=(',', ':'))


class Replica:
    """Apply verified ordered event pages and retain a durable stream cursor."""

    def __init__(self, path, stream, keys):
        if not isinstance(stream, str) or not stream:
            raise ValueError('stream must be a non-empty string')
        self.ledger = Ledger(path)
        self.path = self.ledger.path
        self.stream = stream
        self.keys = keys
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS delta_replica_cursor (
                stream TEXT PRIMARY KEY, point TEXT NOT NULL)""")
            db.execute(
                'CREATE TABLE IF NOT EXISTS delta_replica_seen(stream TEXT,point TEXT,PRIMARY KEY(stream,point))'
            )
            db.execute("""CREATE TABLE IF NOT EXISTS delta_replica_pages (
                stream TEXT NOT NULL, after_point TEXT, points TEXT NOT NULL,
                PRIMARY KEY(stream, after_point, points))""")

    def cursor(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            row = db.execute(
                'SELECT point FROM delta_replica_cursor WHERE stream=?', (self.stream,)
            ).fetchone()
        return None if row is None else row[0]

    def ingest(self, events, *, after=None):
        records = [verify_event(event, keys=self.keys) for event in events]
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                'SELECT point FROM delta_replica_cursor WHERE stream=?', (self.stream,)
            ).fetchone()
            current = None if row is None else row[0]
            points = [record['point'] for record in records]
            if after != current:
                replay = db.execute(
                    'SELECT 1 FROM delta_replica_pages WHERE stream=? AND after_point IS ? AND points=?',
                    (self.stream, after, _page_json(points)),
                ).fetchone()
                if replay is None:
                    raise ValueError('page cursor does not match durable cursor')
                return current
            for record in records:
                for parent in record['parents']:
                    if not db.execute(
                        'SELECT 1 FROM delta_replica_seen WHERE stream=? AND point=?', (self.stream, parent)
                    ).fetchone():
                        raise ValueError('missing stream prerequisite')
                if not db.execute(
                    'INSERT OR IGNORE INTO delta_replica_seen VALUES (?,?)', (self.stream, record['point'])
                ).rowcount:
                    raise ValueError('repeated point in stream')
                point = Ledger._insert(db, record['scope'], record['kind'], record['ref'], record['parents'])
                if point != record['point']:
                    raise ValueError('imported ledger point mismatch')
            if records:
                db.execute(
                    'INSERT OR IGNORE INTO delta_replica_pages(stream,after_point,points) VALUES (?,?,?)',
                    (self.stream, after, _page_json(points)),
                )
                db.execute(
                    """INSERT INTO delta_replica_cursor(stream,point) VALUES (?,?)
                    ON CONFLICT(stream) DO UPDATE SET point=excluded.point""",
                    (self.stream, records[-1]['point']),
                )
            return current if not records else records[-1]['point']
