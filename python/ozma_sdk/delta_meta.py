# SPDX-License-Identifier: MIT
"""Versioned review of groups of change points, including nested groups."""

import json
import sqlite3
from contextlib import closing

from .delta_ledger import Ledger

SCHEMA = 'org.ozma.meta-change/1'


class MetaChanges:
    """Host supplies authenticated actors, policy and independent application evidence checks."""

    def __init__(self, ledger, scope, *, authorize, verify=None):
        if type(scope) is not str or not scope.strip() or not callable(authorize):
            raise ValueError('expected scope and authorization policy')
        self.ledger, self.scope, self.authorize, self.verify = ledger, scope, authorize, verify
        with closing(sqlite3.connect(ledger.path)) as db, db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS meta_heads(scope TEXT,id TEXT,head TEXT,PRIMARY KEY(scope,id))'
            )
            db.execute('CREATE TABLE IF NOT EXISTS meta_revisions(point TEXT PRIMARY KEY)')

    def _allow(self, actor, action, scope, ident):
        if (
            type(actor) is not str
            or not actor.strip()
            or self.authorize(actor, action, scope, ident) is not True
        ):
            raise PermissionError('meta-change operation denied')

    @staticmethod
    def _get(db, point):
        if type(point) is not str:
            raise ValueError('expected ledger point')
        row = db.execute('SELECT scope,kind,ref FROM delta_ledger WHERE point=?', (point,)).fetchone()
        if not row:
            raise ValueError('unknown point')
        return row[0], row[1], json.loads(row[2])

    def _head(self, db, ident):
        row = db.execute('SELECT head FROM meta_heads WHERE scope=? AND id=?', (self.scope, ident)).fetchone()
        return row[0] if row else None

    def _expand(self, db, actor, ident, members):
        pending = list(reversed(members))
        visited = set()
        groups = set()
        leaves = []
        while pending:
            point = pending.pop()
            scope, kind, ref = self._get(db, point)
            if point in visited:
                continue
            visited.add(point)
            self._allow(actor, 'reference', scope, point)
            if kind == SCHEMA:
                if not db.execute('SELECT 1 FROM meta_revisions WHERE point=?', (point,)).fetchone():
                    raise ValueError('not an authoritative meta-change revision')
                if ref['status'] == 'approved':
                    pending.append(ref['proposal'])
                    continue
                group = (scope, ref['id'])
                if group in groups or group == (self.scope, ident):
                    raise ValueError('expected distinct pinned meta-change revision')
                groups.add(group)
                pending.extend(reversed(ref['members']))
            else:
                leaves.append(point)
        if not leaves:
            raise ValueError('empty meta-change')
        return leaves

    def _append(self, db, ref, parents):
        point = Ledger._insert(db, self.scope, SCHEMA, ref, list(dict.fromkeys(parents)))
        if ref['status'] in ('open', 'approved'):
            db.execute('INSERT INTO meta_revisions VALUES (?)', (point,))
        db.execute('INSERT OR REPLACE INTO meta_heads VALUES (?,?,?)', (self.scope, ref['id'], point))
        return point

    def propose(self, actor, ident, title, members, *, expected=None):
        if not all(type(x) is str and x.strip() for x in (ident, title)) or type(members) not in (
            list,
            tuple,
        ):
            raise ValueError('expected identity, title and member list')
        members = list(members)
        if any(type(p) is not str for p in members) or len(set(members)) != len(members):
            raise ValueError('invalid or duplicate member')
        self._allow(actor, 'propose', self.scope, ident)
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if self._head(db, ident) != expected:
                raise ValueError('stale meta-change head')
            prior = self._get(db, expected)[2] if expected else None
            if prior and prior['status'] == 'applied':
                raise ValueError('applied meta-change is closed')
            self._expand(db, actor, ident, members)
            ref = {
                'id': ident,
                'title': title,
                'author': actor,
                'revision': prior['revision'] + 1 if prior else 1,
                'members': members,
                'status': 'open',
            }
            return self._append(db, ref, ([expected] if expected else []) + members)

    def inspect(self, actor, ident):
        self._allow(actor, 'read', self.scope, ident)
        with closing(sqlite3.connect(self.ledger.path)) as db:
            head = self._head(db, ident)
            if head is None:
                raise KeyError('unknown meta-change')
            current = self._get(db, head)[2]
            point = current.get('proposal', head)
            proposal = self._get(db, point)[2]
            leaves = self._expand(db, actor, ident, proposal['members'])
            for evidence in current.get('evidence', {}).values():
                self._allow(actor, 'reference', self._get(db, evidence)[0], evidence)
            return {**proposal, **current, 'head': head, 'proposal': point, 'leaves': leaves}

    def review(self, actor, proposal, accept):
        if type(accept) is not bool:
            raise ValueError('explicit decision required')
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            scope, kind, ref = self._get(db, proposal)
            if (
                scope != self.scope
                or kind != SCHEMA
                or type(ref) is not dict
                or 'id' not in ref
                or 'status' not in ref
                or ref['status'] != 'open'
                or self._head(db, ref['id']) != proposal
            ):
                raise ValueError('expected current proposal')
            self._allow(actor, 'review', scope, ref['id'])
            if actor == ref['author']:
                raise PermissionError('independent reviewer required')
            self._expand(db, actor, ref['id'], ref['members'])
            return self._append(
                db,
                {
                    'id': ref['id'],
                    'revision': ref['revision'],
                    'proposal': proposal,
                    'reviewer': actor,
                    'status': 'approved' if accept else 'rejected',
                },
                [proposal],
            )

    def applied(self, actor, approval, evidence):
        if type(evidence) is not dict or not callable(self.verify):
            raise ValueError('evidence and verifier required')
        evidence = dict(evidence)
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            scope, kind, ref = self._get(db, approval)
            if (
                scope != self.scope
                or kind != SCHEMA
                or type(ref) is not dict
                or 'id' not in ref
                or 'status' not in ref
                or ref['status'] != 'approved'
                or self._head(db, ref['id']) != approval
            ):
                raise ValueError('expected current approval')
            self._allow(actor, 'record', scope, ref['id'])
            members = self._get(db, ref['proposal'])[2]['members']
            leaves = self._expand(db, actor, ref['id'], members)
            if set(evidence) != set(leaves):
                raise ValueError('expected evidence for each leaf')
            descendants = set(self.ledger.impact(approval))
            for leaf in leaves:
                point = evidence[leaf]
                target, _, _ = self._get(db, point)
                self._allow(actor, 'reference', target, point)
                if point not in descendants or self.verify(approval, leaf, point) is not True:
                    raise ValueError('unverified effect')
            return self._append(
                db,
                {**ref, 'status': 'applied', 'approval': approval, 'actor': actor, 'evidence': evidence},
                [approval, *[evidence[leaf] for leaf in leaves]],
            )
