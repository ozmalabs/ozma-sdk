# SPDX-License-Identifier: MIT
"""Durable, restartable host loop for pulling one delta replica stream."""

import math
import sqlite3
import time
from contextlib import closing


class Delivery:
    """Persist retry backoff for a replica stream; credentials stay in the host."""

    def __init__(self, path, stream, *, clock=time.time_ns):
        if not isinstance(stream, str) or not stream:
            raise ValueError('stream must be a non-empty string')
        self.path, self.stream, self.clock = str(path), stream, clock
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS delta_delivery (
                stream TEXT PRIMARY KEY, failures INTEGER NOT NULL,
                retry_at INTEGER NOT NULL, error TEXT)""")
            db.execute('INSERT OR IGNORE INTO delta_delivery VALUES (?,0,0,NULL)', (stream,))

    def status(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            row = db.execute(
                'SELECT failures,retry_at,error FROM delta_delivery WHERE stream=?', (self.stream,)
            ).fetchone()
        return {'stream': self.stream, 'failures': row[0], 'retry_at': row[1], 'error': row[2]}

    def tick(self, replica, fetch, *, limit=100):
        from .infra_lock import scope_lock

        if type(limit) is not int or not 1 <= limit <= 250:
            raise ValueError('invalid page limit')
        if replica.stream != self.stream:
            raise ValueError('replica stream mismatch')
        now = self.clock()
        status = self.status()
        if now < status['retry_at']:
            return 0
        with scope_lock(self.path, 'delta-delivery:' + self.stream):
            now = self.clock()
            status = self.status()
            if now < status['retry_at']:
                return 0
            try:
                count = fetch(replica, limit)
                if type(count) is not int or not 0 <= count <= limit:
                    raise ValueError('invalid page count')
            except Exception as exc:
                failures = status['failures'] + 1
                delay = min(300, 2 ** min(failures - 1, 8)) * 1_000_000_000
                with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
                    db.execute(
                        'UPDATE delta_delivery SET failures=?,retry_at=?,error=? WHERE stream=?',
                        (failures, self.clock() + delay, type(exc).__name__, self.stream),
                    )
                raise
            with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
                db.execute(
                    'UPDATE delta_delivery SET failures=0,retry_at=0,error=NULL WHERE stream=?',
                    (self.stream,),
                )
            return count

    def serve(self, replica, fetch, stop, *, interval=5, on_error=None):
        if (
            replica.stream != self.stream
            or not callable(fetch)
            or not math.isfinite(interval)
            or interval <= 0
        ):
            raise ValueError('invalid delivery configuration')
        while not stop.is_set():
            try:
                self.tick(replica, fetch)
            except Exception as exc:  # noqa: BLE001 - failure type and retry time persisted by tick
                if on_error is not None:
                    on_error(exc)
            status = self.status()
            delay = max(0, status['retry_at'] - self.clock()) / 1_000_000_000
            stop.wait(max(interval, delay))
