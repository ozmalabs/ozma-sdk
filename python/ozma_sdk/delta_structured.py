# SPDX-License-Identifier: MIT
"""Transactional review of paragraph and cell edits, using trusted host principals."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy

from . import delta_structure as structure
from .coauthor import Conflict
from .delta_blocks import ids, rearrange
from .delta_merge import rebase_blocks
from .delta_typed import calculate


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

    @staticmethod
    def _record(data, item):
        events = data.setdefault('events', [])
        events.append(
            {
                'proposal': item['id'],
                'status': item['status'],
                'revision': data['state']['revision'],
                'kind': 'structure' if 'operations' in item else 'typed' if 'bindings' in item else 'text',
                'sequence': len(events) + 1,
            }
        )

    def project(self, actor, ledger, *, parents=()):
        with closing(sqlite3.connect(self.path)) as db:
            events = self._load(db, actor, 'publish').get('events', [])
        last = None
        for event in events:
            last = ledger.append(
                self.resource, 'structured-review/1', event, parents=[last] if last else parents
            )
        return last

    @staticmethod
    def _structure(data, base, operations, original=None):
        state = data['state']
        if type(base) is not int or (base != state['revision'] and original is None):
            raise Conflict('structural revision changed')
        if base == state['revision']:
            candidate = rearrange(state, operations)
        else:
            candidate = rebase_blocks(original, state, operations)
            for op in operations:
                if op['op'] in ('move', 'delete'):
                    block = next((b for b in original['blocks'] if b['id'] == op['id']), None)
                    if block and any(
                        data['changed'].get(i, 0) > base for i in ids({**original, 'blocks': [block]})
                    ):
                        raise Conflict('target modified since proposal')
        retired = set(data.get('retired', []))
        for op in operations:
            if op['op'] == 'insert' and retired.intersection(ids({**state, 'blocks': [op['block']]})):
                raise Conflict('retired document identity')
        return candidate

    def propose_blocks(self, actor, base, operations):
        operations = deepcopy(operations)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            data = self._load(db, actor, 'edit')
            self._structure(data, base, operations)
            ident = len(data['reviews']) + 1
            item = {'id': ident, 'author': actor, 'base': base, 'operations': operations, 'status': 'pending'}
            data.setdefault('baselines', {})[str(ident)] = data['state']
            data['reviews'].append(item)
            self._record(data, item)
            self._save(db, data)
            return ident

    def snapshot(self, actor):
        with closing(sqlite3.connect(self.path)) as db:
            return self._load(db, actor, 'read')['state']

    def reviews(self, actor):
        with closing(sqlite3.connect(self.path)) as db:
            return self._load(db, actor, 'review')['reviews']

    def review_view(self, actor):
        """Read both the accepted state and pending proposals at one SQLite snapshot."""
        with closing(sqlite3.connect(self.path)) as db:
            if self.authorize(self.resource, actor, 'read') is not True:
                raise PermissionError('operation denied')
            data = self._load(db, actor, 'review')
            return {
                'state': data['state'],
                'reviews': [item for item in data['reviews'] if item['status'] == 'pending'],
            }

    @staticmethod
    def _check(data, base, edits):
        if type(base) is not int or not 0 <= base <= data['state']['revision'] or not edits:
            raise ValueError('invalid revision or empty proposal')
        candidate = structure.replace(data['state'], edits)
        for edit in edits:
            if edit['before'] == edit['after'] or data['changed'].get(edit['target'], 0) > base:
                raise Conflict('stale or unchanged target')
        return candidate

    def typed_snapshot(self, actor):
        with closing(sqlite3.connect(self.path)) as db:
            data = self._load(db, actor, 'read')
            return {k: data.get(k) for k in ('state', 'bindings', 'calculation')}

    def propose(self, actor, base, edits, *, receipt=None, bindings=None):
        edits = deepcopy(edits)
        bindings = deepcopy(bindings)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            data = self._load(db, actor, 'edit')
            if receipt is not None:
                if type(receipt) is not str or not receipt.strip():
                    raise ValueError('invalid proposal receipt')
                previous = data.setdefault('receipts', {}).get(receipt)
                if previous:
                    item = data['reviews'][previous - 1]
                    if (item['author'], item['base'], item['edits'], item.get('bindings')) != (
                        actor,
                        base,
                        edits,
                        bindings,
                    ):
                        raise Conflict('receipt reused for different proposal')
                    return previous
            if bindings is None:
                self._check(data, base, edits)
            else:
                if type(base) is not int or base != data['state']['revision'] or type(edits) is not list:
                    raise Conflict('typed baseline changed')
                if not edits and data.get('bindings') == bindings:
                    raise ValueError('unchanged bindings')
                candidate = structure.replace(data['state'], edits)
                calculate(candidate, bindings)
            ident = len(data['reviews']) + 1
            data['reviews'].append(
                {'id': ident, 'author': actor, 'base': base, 'edits': edits, 'status': 'pending'}
            )
            if receipt is not None:
                data['receipts'][receipt] = ident
            if bindings is not None:
                data['reviews'][-1]['bindings'] = bindings
            self._record(data, data['reviews'][-1])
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
                if 'operations' in item:
                    candidate = self._structure(
                        data, item['base'], item['operations'], data.get('baselines', {}).get(str(ident))
                    )
                    old, new = ids(data['state']), ids(candidate)
                    data.setdefault('retired', []).extend(sorted(old - new))
                    for target in new - old:
                        data['changed'][target] = candidate['revision']
                elif 'bindings' in item:
                    if item['base'] != data['state']['revision']:
                        raise Conflict('typed baseline changed')
                    candidate = structure.replace(data['state'], item['edits'])
                    data['bindings'] = item['bindings']
                    data['typed_revision'] = candidate['revision']
                else:
                    if item['base'] < data.get('typed_revision', 0):
                        raise Conflict('cell semantics changed')
                    candidate = self._check(data, item['base'], item['edits'])
                if 'bindings' in data:
                    data['calculation'] = calculate(candidate, data['bindings'])
                if self.validate(deepcopy(candidate)) is not True:
                    raise ValueError('contract rejected proposal')
                data['state'] = candidate
                item['revision'] = candidate['revision']
                for edit in item.get('edits', []):
                    data['changed'][edit['target']] = candidate['revision']
            item.update(status='accepted' if accept else 'rejected', reviewer=actor)
            data.get('baselines', {}).pop(str(ident), None)
            self._record(data, item)
            self._save(db, data)
            return item

    def disclose(self, actor, allowed):
        if not callable(allowed):
            raise TypeError('expected host disclosure policy')
        with closing(sqlite3.connect(self.path)) as db:
            data = self._load(db, actor, 'disclose')
        return {k: v for k, v in structure.targets(data['state']).items() if allowed(actor, k) is True}
