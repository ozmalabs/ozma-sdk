# SPDX-License-Identifier: MIT
"""Persistent, process-safe SQLite scheduler for trusted local handlers."""

import secrets
import sqlite3
import time
from contextlib import closing


class Schedule:
    """A persistent interval schedule. SQLite storage must be shared by workers."""

    def __init__(self, path, *, clock=time.time_ns):
        self.path = path
        self.clock = clock
        with closing(self._connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS schedule (
                name TEXT PRIMARY KEY, interval_ns INTEGER NOT NULL,
                next_due_ns INTEGER NOT NULL, claim TEXT, claim_until_ns INTEGER)""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute('PRAGMA busy_timeout=30000')
        return db

    def register(self, name, interval_ns):
        if type(name) is not str or not name.strip():
            raise ValueError('name must be a non-empty string')
        if type(interval_ns) is not int or interval_ns <= 0:
            raise ValueError('interval_ns must be a positive integer')
        now = self.clock()
        db = self._connect()
        try:
            db.execute(
                """INSERT INTO schedule(name, interval_ns, next_due_ns)
                VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE SET interval_ns=excluded.interval_ns""",
                (name, interval_ns, now),
            )
        finally:
            db.close()

    def run_due(self, handlers, *, lease_ns):
        """Claim and run due registered handlers; return claimed name -> success."""
        if type(lease_ns) is not int or lease_ns <= 0:
            raise ValueError('lease_ns must be a positive integer')
        results = {}
        for name, handler in handlers.items():
            if not callable(handler):
                continue
            token = secrets.token_hex(16)
            db = self._connect()
            try:
                db.execute('BEGIN IMMEDIATE')
                now = self.clock()
                row = db.execute(
                    """SELECT interval_ns, next_due_ns FROM schedule
                    WHERE name=? AND next_due_ns<=?
                    AND (claim IS NULL OR claim_until_ns<=?)""",
                    (name, now, now),
                ).fetchone()
                if row is None:
                    db.execute('COMMIT')
                    continue
                interval, due = row
                changed = db.execute(
                    """UPDATE schedule SET claim=?, claim_until_ns=?
                    WHERE name=? AND next_due_ns=? AND (claim IS NULL OR claim_until_ns<=?)""",
                    (token, now + lease_ns, name, due, now),
                ).rowcount
                db.execute('COMMIT')
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
            if not changed:
                continue
            try:
                handler()
                results[name] = True
            except Exception:  # noqa: BLE001 - record per-handler failure and continue unrelated jobs
                results[name] = False
            with closing(self._connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                completed = self.clock()
                next_due = due + ((max(completed, now) - due) // interval + 1) * interval
                changed = db.execute(
                    """UPDATE schedule SET next_due_ns=?,claim=NULL,claim_until_ns=NULL
                    WHERE name=? AND claim=? AND claim_until_ns>?""",
                    (next_due, name, token, completed),
                ).rowcount
                if not changed:
                    results[name] = False
        return results
