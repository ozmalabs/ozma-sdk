# SPDX-License-Identifier: MIT
"""Persistent polling observations for provider drift."""

import json
import math
import sqlite3
import threading
from contextlib import closing

from .infra_lock import scope_lock


def _flat(value):
    if type(value) is not dict or any(type(k) is not str for k in value):
        return False
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False
        )
        decoded = json.loads(encoded)
    except (TypeError, ValueError, UnicodeError):
        return False
    return type(decoded) is dict and all(
        type(v) in (str, int, float, bool, type(None)) for v in decoded.values()
    )


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


class Observer:
    """Record only changes to a provider's flat JSON observation."""

    def __init__(self, path, scope):
        if type(scope) is not str or not scope.strip():
            raise ValueError('scope must be a non-empty string')
        self.path = str(path)
        self.scope = scope
        self._lock = threading.Lock()
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS delta_observations (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL, status TEXT NOT NULL,
                expected TEXT NOT NULL, actual TEXT)""")

    def sample(self, read, expected):
        if not _flat(expected):
            raise ValueError('expected must be a flat JSON object')
        expected_text = _encode(expected)
        with self._lock, scope_lock(self.path, self.scope):
            try:
                actual = read()
                if not _flat(actual):
                    actual = None
                    status = 'unknown'
                else:
                    status = 'matched' if _encode(actual) == expected_text else 'drifted'
            except Exception:  # noqa: BLE001 - read failures are unknown observations
                actual = None
                status = 'unknown'
            actual_text = None if actual is None else _encode(actual)
            with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute(
                    'SELECT sequence,status,expected,actual FROM delta_observations '
                    'WHERE scope=? ORDER BY sequence DESC LIMIT 1',
                    (self.scope,),
                ).fetchone()
                if row is None or row[1:] != (status, expected_text, actual_text):
                    cursor = db.execute(
                        'INSERT INTO delta_observations(scope,status,expected,actual) VALUES (?,?,?,?)',
                        (self.scope, status, expected_text, actual_text),
                    )
                    sequence = cursor.lastrowid
                else:
                    sequence = row[0]
            return {
                'sequence': sequence,
                'scope': self.scope,
                'status': status,
                'expected': json.loads(expected_text),
                'actual': None if actual_text is None else json.loads(actual_text),
            }

    def serve(self, read, expected, stop, interval=5):
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError('invalid interval')
        while not stop.is_set():
            self.sample(read, expected)
            if stop.wait(interval):
                break

    def project(self, ledger, parents=()):
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            rows = db.execute(
                'SELECT sequence,status FROM delta_observations WHERE scope=? ORDER BY sequence',
                (self.scope,),
            ).fetchall()
        return [
            ledger.append(self.scope, 'observation', {'sequence': seq, 'status': status}, parents=parents)
            for seq, status in rows
        ]
