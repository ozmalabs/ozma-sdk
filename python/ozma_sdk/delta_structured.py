# SPDX-License-Identifier: MIT
"""Transactional review of paragraph and cell edits, using trusted host principals."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy

from . import delta_structure as structure
from .coauthor import Conflict


class Structured:
    def __init__(self, path, initial, *, authorize, validate):
        initial = deepcopy(initial)
        structure.validate(initial)
        if not callable(authorize) or not callable(validate):
            raise TypeError('authorization and validation callbacks required')
        self.path, self.authorize, self.validate = path, authorize, validate
        self.resource = initial['resource_id']
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS structured(resource TEXT PRIMARY KEY, body TEXT)')
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM structured WHERE resource=?', (self.resource,)).fetchone():
                if initial['revision'] != 0 or validate(deepcopy(initial)) is not True:
                    raise ValueError('invalid initial state')
                db.execute(
                    'INSERT INTO structured VALUES (?,?)',
                    (self.resource, json.dumps({'state': initial, 'reviews': [], 'changed': {}})),
                )

    def _load(self, db, actor, action):
        if (
            type(actor) is not str
            or not actor.strip()
            or self.authorize(self.resource, actor, action) is not True
        ):
            raise PermissionError('operation denied')
        return json.loads(
            db.execute('SELECT body FROM structured WHERE resource=?', (self.resource,)).fetchone()[0]
        )

    def _save(self, db, data):
        db.execute('UPDATE structured SET body=? WHERE resource=?', (json.dumps(data), self.resource))

    def snapshot(self, actor):
        with closing(sqlite3.connect(self.path)) as db:
            return self._load(db, actor, 'read')['state']

    def reviews(self, actor):
        with closing(sqlite3.connect(self.path)) as db:
            return self._load(db, actor, 'review')['reviews']

    @staticmethod
    def _check(data, base, edits):
        if type(base) is not int or not 0 <= base <= data['state']['revision'] or not edits:
            raise ValueError('invalid revision or empty proposal')
        candidate = structure.replace(data['state'], edits)
        for edit in edits:
            if edit['before'] == edit['after'] or data['changed'].get(edit['target'], 0) > base:
                raise Conflict('stale or unchanged target')
        return candidate

    def propose(self, actor, base, edits):
        edits = deepcopy(edits)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            data = self._load(db, actor, 'edit')
            self._check(data, base, edits)
            ident = len(data['reviews']) + 1
            data['reviews'].append(
                {'id': ident, 'author': actor, 'base': base, 'edits': edits, 'status': 'pending'}
            )
            self._save(db, data)
            return ident

    def review(self, actor, ident, accept):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            data = self._load(db, actor, 'review')
            if type(accept) is not bool or type(ident) is not int or not 1 <= ident <= len(data['reviews']):
                raise ValueError('invalid review')
            item = data['reviews'][ident - 1]
            if item['status'] != 'pending':
                raise Conflict('proposal already reviewed')
            if accept:
                candidate = self._check(data, item['base'], item['edits'])
                if self.validate(deepcopy(candidate)) is not True:
                    raise ValueError('contract rejected proposal')
                data['state'] = candidate
                item['revision'] = candidate['revision']
                for edit in item['edits']:
                    data['changed'][edit['target']] = candidate['revision']
            item.update(status='accepted' if accept else 'rejected', reviewer=actor)
            self._save(db, data)
            return item

    def disclose(self, actor, allowed):
        if not callable(allowed):
            raise TypeError('expected host disclosure policy')
        with closing(sqlite3.connect(self.path)) as db:
            data = self._load(db, actor, 'disclose')
        return {k: v for k, v in structure.targets(data['state']).items() if allowed(actor, k) is True}
