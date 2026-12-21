# SPDX-License-Identifier: MIT
"""Durable projection of observed Word edits into structured proposals."""

import hashlib
import json
import os
import sqlite3
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from .coauthor import Conflict
from .delta_word import word_edits


class OfficeSync:
    """Consume recorded Graph events one at a time; resolution is host-authorized."""

    def __init__(self, path, changes):
        path = os.fspath(path)
        if type(path) is not str or not path:
            raise ValueError('path must be a nonempty string')
        if not callable(getattr(changes, 'events', None)) or not callable(getattr(changes, 'download', None)):
            raise TypeError('changes must provide events and download')
        self.changes = changes
        self.path = path
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.execute(
            'CREATE TABLE IF NOT EXISTS office_progress(drive TEXT PRIMARY KEY, seq INTEGER NOT NULL)'
        )
        self._db.execute(
            'CREATE TABLE IF NOT EXISTS office_outcomes(drive TEXT NOT NULL, seq INTEGER NOT NULL, outcome TEXT NOT NULL, detail TEXT, PRIMARY KEY(drive,seq))'
        )

    def tick(self, resolve):
        if not callable(resolve):
            raise TypeError('resolve must be callable')
        drive = getattr(getattr(self.changes, 'drive', None), 'drive_id', None)
        if type(drive) is not str or not drive:
            raise ValueError('missing drive identity')
        from .infra_lock import scope_lock

        with scope_lock(self.path, drive):
            return self._process(drive, resolve)

    def _process(self, drive, resolve):
        row = self._db.execute('SELECT seq FROM office_progress WHERE drive=?', (drive,)).fetchone()
        after = row[0] if row else 0
        events = self.changes.events(after)
        if not events:
            return None
        event = events[0]
        seq = event['seq']
        if event['deleted']:
            return self._finish(drive, seq, 'deleted')
        mapping = resolve(event['item'])
        if mapping is None:
            return self._finish(drive, seq, 'unmapped')
        document, actor, base = mapping
        if document.resource != base['resource_id']:
            raise ValueError('wrong resource mapping')
        try:
            item, etag, data = self.changes.download(seq)
        except ValueError as exc:
            if str(exc) != 'Graph event superseded':
                raise
            return self._finish(drive, seq, 'stale')
        if (item, etag) != (event['item'], event['etag']):
            raise ValueError('inconsistent download')
        try:
            edits = word_edits(base, data)
        except (ValueError, KeyError, TypeError, BadZipFile, ParseError):
            return self._finish(drive, seq, 'stale')
        if not edits:
            return self._finish(drive, seq, 'no_text_changes')
        receipt = hashlib.sha256(
            json.dumps([drive, item, etag], ensure_ascii=False, separators=(',', ':')).encode()
        ).hexdigest()
        try:
            result = document.propose(actor, base['revision'], edits, receipt=receipt)
        except (Conflict, ValueError):
            return self._finish(drive, seq, 'conflict')
        return self._finish(drive, seq, 'proposed', result)

    def _finish(self, drive, seq, outcome, detail=None):
        payload = None if detail is None else json.dumps(detail, default=str, separators=(',', ':'))
        self._db.execute('BEGIN IMMEDIATE')
        try:
            self._db.execute('INSERT INTO office_outcomes VALUES(?,?,?,?)', (drive, seq, outcome, payload))
            self._db.execute('INSERT OR REPLACE INTO office_progress VALUES(?,?)', (drive, seq))
            self._db.execute('COMMIT')
        except BaseException:
            self._db.execute('ROLLBACK')
            raise
        return outcome

    def progress(self, drive='default'):
        row = self._db.execute('SELECT seq FROM office_progress WHERE drive=?', (drive,)).fetchone()
        return row[0] if row else 0

    def outcomes(self, drive='default'):
        return [
            {'seq': seq, 'outcome': outcome, 'detail': detail}
            for seq, outcome, detail in self._db.execute(
                'SELECT seq,outcome,detail FROM office_outcomes WHERE drive=? ORDER BY seq', (drive,)
            )
        ]

    def close(self):
        self._db.close()
