# SPDX-License-Identifier: MIT
"""Durable SQLite queue for fenced, explicitly reconciled work."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager


def _json(value):
    try:
        encoded = json.dumps(value, allow_nan=False, sort_keys=True, separators=(',', ':'))
        if json.loads(encoded) != value:
            raise ValueError('non-JSON value')
        return encoded
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('value must be JSON-compatible') from exc


def _loads(value):
    def bad(_):
        raise ValueError('invalid JSON constant')

    return json.loads(value, parse_constant=bad)


class WorkQueue:
    def __init__(self, path, clock=time.time_ns):
        self.path = str(path)
        self.clock = clock
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS work (
                attempt TEXT PRIMARY KEY, assignee TEXT NOT NULL, capability TEXT NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL, token TEXT,
                expires INTEGER, result TEXT)""")

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=30, isolation_level=None)) as db, db:
            yield db

    def enqueue(self, attempt, assignee, capability, payload):
        if any(type(v) is not str or not v for v in (attempt, assignee, capability)):
            raise ValueError('attempt, assignee, and capability must be non-empty strings')
        encoded = _json(payload)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                'SELECT assignee, capability, payload FROM work WHERE attempt=?', (attempt,)
            ).fetchone()
            if row is None:
                db.execute(
                    'INSERT INTO work VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL)',
                    (attempt, assignee, capability, encoded, 'queued'),
                )
            elif row != (assignee, capability, encoded):
                raise ValueError('attempt already exists with different work')
            db.commit()

    def claim(self, actor, ttl_ns):
        if type(actor) is not str or not actor or type(ttl_ns) is not int or ttl_ns <= 0:
            raise ValueError('invalid actor or ttl')
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            now = self.clock()
            row = db.execute(
                "SELECT attempt, payload, capability FROM work WHERE assignee=? AND (status='queued' OR (status='claimed' AND expires<=?)) ORDER BY rowid LIMIT 1",
                (actor, now),
            ).fetchone()
            if row is None:
                db.commit()
                return None
            attempt, payload, capability = row
            token = secrets.token_urlsafe(32)
            db.execute(
                "UPDATE work SET status='claimed', token=?, expires=? WHERE attempt=?",
                (token, now + ttl_ns, attempt),
            )
            db.commit()
            return {'attempt': attempt, 'token': token, 'payload': _loads(payload), 'capability': capability}

    def hold(self, attempt, token):
        """Quarantine invalid work before any effect; operator can release it after correction."""
        with self._connect() as db:
            # A competing writer may outlast this claim. Sample time under the write lock.
            db.execute('BEGIN IMMEDIATE')
            db.execute(
                "UPDATE work SET status='held',token=NULL WHERE attempt=? AND token=? AND status='claimed' AND expires>?",
                (attempt, token, self.clock()),
            )
            db.commit()

    def release(self, attempt):
        with self._connect() as db:
            if not db.execute(
                "UPDATE work SET status='queued' WHERE attempt=? AND status='held'", (attempt,)
            ).rowcount:
                raise ValueError('work is not held')

    def start(self, attempt, token):
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute(
                "UPDATE work SET status='running' WHERE attempt=? AND token=? AND status='claimed' AND expires>?",
                (attempt, token, self.clock()),
            ).rowcount
            db.commit()
        if not changed:
            raise ValueError('stale or invalid claim')

    def finish(self, attempt, token, result):
        encoded = _json(result)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute(
                "UPDATE work SET status='finished', result=?, token=NULL WHERE attempt=? AND token=? AND status='running' AND expires>?",
                (encoded, attempt, token, self.clock()),
            ).rowcount
            db.commit()
        if not changed:
            raise ValueError('stale or invalid running claim')

    def reconcile(self, attempt, result):
        encoded = _json(result)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute(
                "UPDATE work SET status='finished', result=?, token=NULL WHERE attempt=? AND status='running' AND expires<=?",
                (encoded, attempt, self.clock()),
            ).rowcount
            db.commit()
        if not changed:
            raise ValueError('attempt is not an expired running claim')

    def get(self, attempt):
        with self._connect() as db:
            row = db.execute('SELECT status, result FROM work WHERE attempt=?', (attempt,)).fetchone()
        if row is None:
            return None
        return {'attempt': attempt, 'status': row[0], 'result': None if row[1] is None else _loads(row[1])}
