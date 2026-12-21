# SPDX-License-Identifier: MIT
"""Durable, page-at-a-time Microsoft Graph drive delta synchronization."""

import json
import os
import secrets
import sqlite3
import threading
from urllib.parse import urlsplit

_GRAPH_ROOT = 'https://graph.microsoft.com/v1.0/drives/'


class GraphChanges:
    """Consume Graph delta pages into a local SQLite event log."""

    def __init__(self, path, drive, *, subscription=None, client_state=None):
        path = os.fspath(path)
        if type(path) is not str or not path:
            raise ValueError('path must be a nonempty string')
        if not hasattr(drive, 'drive_id') or not callable(getattr(drive, '_request', None)):
            raise TypeError('drive must be a GraphDrive')
        self.drive = drive
        from urllib.parse import quote

        self._prefix = _GRAPH_ROOT + quote(drive.drive_id, safe='') + '/'
        self._drive_path = urlsplit(self._prefix).path
        self._subscription = subscription
        self._client_state = client_state
        self._wake = threading.Event()
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute('CREATE TABLE IF NOT EXISTS graph_identity(id INTEGER PRIMARY KEY, drive TEXT)')
        self._db.execute('INSERT OR IGNORE INTO graph_identity VALUES(1,?)', (drive.drive_id,))
        if self._db.execute('SELECT drive FROM graph_identity WHERE id=1').fetchone()[0] != drive.drive_id:
            self.close()
            raise ValueError('different Graph drive')
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.execute(
            'CREATE TABLE IF NOT EXISTS graph_cursor (key INTEGER PRIMARY KEY CHECK(key=1), url TEXT, generation INTEGER)'
        )
        self._db.execute(
            'CREATE TABLE IF NOT EXISTS graph_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL, etag TEXT, deleted INTEGER NOT NULL)'
        )

    def _valid_url(self, url):
        if type(url) is not str:
            raise ValueError('invalid Graph continuation')
        parsed = urlsplit(url)
        if (
            parsed.scheme != 'https'
            or parsed.netloc != 'graph.microsoft.com'
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.path != self._drive_path + 'root/delta'
        ):
            raise ValueError('invalid Graph continuation')
        return url

    def tick(self):
        self._wake.clear()
        try:
            return self._page()
        except Exception:
            self._wake.set()
            raise

    def _page(self):
        row = self._db.execute('SELECT url,generation FROM graph_cursor WHERE key=1').fetchone()
        url = row[0] if row else self._prefix + 'root/delta'
        status, _, body = self.drive._request(self._valid_url(url), 'GET')
        if status != 200:
            raise ValueError('Microsoft Graph delta request failed')
        try:
            data = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ValueError('invalid Graph delta page') from None
        if type(data) is not dict or type(data.get('value')) is not list:
            raise ValueError('invalid Graph delta page')
        next_url = data.get('@odata.nextLink', data.get('@odata.deltaLink'))
        if ('@odata.nextLink' in data) == ('@odata.deltaLink' in data):
            raise ValueError('expected one continuation')
        self._valid_url(next_url)
        records = []
        for item in data['value']:
            if type(item) is not dict or type(item.get('id')) is not str or not item['id']:
                raise ValueError('invalid Graph delta item')
            deleted = 'deleted' in item
            if deleted and type(item['deleted']) is not dict:
                raise ValueError('malformed deletion')
            etag = item.get('eTag')
            if not deleted and (type(etag) is not str or not etag):
                raise ValueError('invalid Graph delta item')
            records.append((item['id'], etag if not deleted else None, int(deleted)))
        self._db.execute('BEGIN IMMEDIATE')
        try:
            if self._db.execute('SELECT url,generation FROM graph_cursor WHERE key=1').fetchone() != row:
                raise ValueError('Graph cursor advanced concurrently')
            self._db.executemany('INSERT INTO graph_events(item,etag,deleted) VALUES(?,?,?)', records)
            self._db.execute(
                'INSERT OR REPLACE INTO graph_cursor VALUES(1,?,?)', (next_url, row[1] + 1 if row else 1)
            )
            self._db.execute('COMMIT')
        except BaseException:
            self._db.execute('ROLLBACK')
            raise
        if '@odata.nextLink' in data:
            self._wake.set()
        return len(records)

    def events(self, after=0):
        if type(after) is not int or after < 0:
            raise ValueError('after must be a nonnegative integer')
        rows = self._db.execute(
            'SELECT seq,item,etag,deleted FROM graph_events WHERE seq>? ORDER BY seq', (after,)
        )
        return [
            {'seq': seq, 'item': item, 'etag': etag, 'deleted': bool(deleted)}
            for seq, item, etag, deleted in rows
        ]

    def notify(self, subscription, client_state):
        if (
            not self._subscription
            or not self._client_state
            or subscription != self._subscription
            or type(client_state) is not str
            or not secrets.compare_digest(client_state.encode(), self._client_state.encode())
        ):
            return False
        self._wake.set()
        return True

    def download(self, seq):
        """Retrieve precisely the observed version, never silently substitute later bytes."""
        if type(seq) is not int or seq <= 0:
            raise ValueError('invalid Graph event')
        row = self._db.execute('SELECT item,etag,deleted FROM graph_events WHERE seq=?', (seq,)).fetchone()
        if not row or row[2]:
            raise ValueError('missing or deleted item')
        etag, data = self.drive.download(row[0])
        if etag != row[1]:
            raise ValueError('Graph event superseded')
        return row[0], etag, data

    def wait(self, timeout=None):
        return self._wake.wait(timeout)

    def close(self):
        self._db.close()
