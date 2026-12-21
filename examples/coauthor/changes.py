# SPDX-License-Identifier: MIT
"""Condition-based long polling for a coauthoring Document."""

import sqlite3
from contextlib import closing
from threading import Condition
from time import monotonic
from typing import ClassVar


class Changes:
    """Explicit endpoint dispatcher and in-memory change cursor for a Document."""

    _ENDPOINTS: ClassVar = {
        '/state': 'state',
        '/presence': 'presence',
        '/edit': 'edit',
        '/review': 'review',
        '/leave': 'leave',
        '/splice': 'splice',
        '/comment': 'comment',
        '/reply': 'reply',
        '/resolve': 'resolve',
        '/review_many': 'review_many',
        '/submit': 'submit',
    }

    def __init__(self, document, heartbeat=10):
        if heartbeat <= 0:
            raise ValueError('heartbeat must be positive')
        self.document, self.heartbeat = document, heartbeat
        self.condition = Condition()
        self.cursor = 0
        self._snapshot = None

    def _get_snapshot(self):
        with closing(sqlite3.connect(self.document.path)) as db:
            durable = db.execute('SELECT state FROM coauthor WHERE id=1').fetchone()[0]
        presence = tuple(
            sorted((key, p['name'], p['start'], p['end']) for key, p in self.document.people.items())
        )
        return durable, presence

    def _changed_if_needed(self):
        with self.condition, self.document.lock:
            snapshot = self._get_snapshot()
            if self._snapshot is None:
                self._snapshot = snapshot
            elif snapshot != self._snapshot:
                self._snapshot = snapshot
                self.cursor += 1
                self.condition.notify_all()

    def call(self, action, data):
        if action == '/changes':
            return self.changes(**data)
        if action == '/join':
            result = {'token': self.document.join(data['name'], review=True)}
        elif action in self._ENDPOINTS:
            result = getattr(self.document, self._ENDPOINTS[action])(**data)
        else:
            raise ValueError('unknown action')
        self._changed_if_needed()
        return result

    def changes(self, token, after):
        if type(after) is not int or after < 0:
            raise ValueError('after must be a nonnegative integer')
        self.document.state(token)  # authenticate before entering a blocking wait
        self._changed_if_needed()
        deadline = monotonic() + self.heartbeat
        with self.condition:
            while self.cursor == after:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                self.condition.wait(remaining)
                with self.document.lock:
                    before = len(self.document.people)
                    self.document._expire()
                    expired = before != len(self.document.people)
                if expired:
                    self.cursor += 1
                    self.condition.notify_all()
            cursor = self.cursor
        return {'cursor': cursor, 'state': self.document.state(token)}
