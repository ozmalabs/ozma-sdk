# SPDX-License-Identifier: MIT
"""Durable local edit proposals, single-flight execution and immutable observations."""

import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from .delta_changes import Changes
from .delta_ledger import Ledger
from .delta_locations import Locations

SCOPE = 'ozagia:edits'
RECEIPT = 'ozagia-edit/1'
PREPARED = 'ozagia-prepared/1'


def history(database, path, *, resource_id=None, limit=100):
    """Read without opening the representation or initializing a missing database."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('invalid history limit')
    database = Path(database)
    if not database.exists():
        return {'file': path, 'history': [], 'pending': [], 'resource_id': None}
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        active, paths, _ = Locations(None, SCOPE)._state(db)
        ids = paths.get(path, [])
        if resource_id and resource_id not in ids:
            raise ValueError('unknown resource at location')
        rid = resource_id or active.get(path) or (ids[-1] if ids else None)
        result = {
            'file': path,
            'resource_id': rid,
            'active_id': active.get(path),
            'identities': ids,
            'history': [],
            'pending': [],
        }
        query = """SELECT point,ref,parents FROM delta_ledger WHERE scope=? AND kind=? AND
        (json_extract(ref,'$.resource_id')=? OR (json_extract(ref,'$.resource_id') IS NULL
        AND json_extract(ref,'$.path')=? AND ? IS NULL)) ORDER BY seq DESC LIMIT ?"""
        for point, raw, parents in db.execute(query, (SCOPE, RECEIPT, rid, path, resource_id, limit)):
            ref = json.loads(raw)
            result['history'].append(
                {
                    'point': point,
                    'parents': json.loads(parents),
                    **{k: v for k, v in ref.items() if k not in ('operations', 'backup')},
                }
            )
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='edit_pending'").fetchone():
            result['pending'] = [
                row[0]
                for row in db.execute(
                    'SELECT point FROM edit_pending WHERE scope=? AND resource=?', (SCOPE, rid)
                )
            ]
        return result


class EditLog:
    def __init__(self, database, *, authorize, admit):
        self.ledger = Ledger(database)
        self.locations = Locations(self.ledger, SCOPE)
        self.changes = Changes(self.ledger, SCOPE, authorize=authorize, admit=admit)
        with self._tx() as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS edit_pending(scope TEXT,resource TEXT,point TEXT UNIQUE,PRIMARY KEY(scope,resource))'
            )

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.ledger.path, timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def prepare(self, actor, reviewer, ref):
        rid = self.locations.bind(ref['path'], expected=ref.get('resource_id'))
        if history(self.ledger.path, ref['path'], resource_id=rid)['pending']:
            raise ValueError('pending execution requires reconciliation')
        attempt = uuid.uuid4().hex
        target = 'desired:' + rid
        policy = 'policy:' + rid
        changes = self.changes
        try:
            base = changes.read(actor, target)['point']
        except KeyError:
            try:
                changes.read(actor, policy)
            except KeyError:
                changes.create(actor, policy, 'policy', {'reviewers': [reviewer], 'quorum': 1})
            base = changes.create(actor, target, 'desired-effect', {'revision': ref['before']}, policy=policy)
        proposal = 'proposal:' + attempt
        desired = {**ref, 'resource_id': rid, 'attempt': attempt}
        pin = changes.propose(actor, proposal, target, base, 'Apply reviewed candidate', desired)
        decision = changes.review(reviewer, proposal, pin, True)
        accepted = changes.read(actor, target)
        if accepted['value'] != desired:
            raise ValueError('admission not satisfied')
        with self._tx() as db:
            active, _, last = self.locations._state(db)
            if active.get(ref['path']) != rid or changes._get(db, target)['point'] != accepted['point']:
                raise ValueError('stale resource or admission')
            if db.execute('SELECT 1 FROM edit_pending WHERE scope=? AND resource=?', (SCOPE, rid)).fetchone():
                raise ValueError('pending execution requires reconciliation')
            prev = db.execute(
                "SELECT point FROM delta_ledger WHERE scope=? AND kind=? AND json_extract(ref,'$.resource_id')=? ORDER BY seq DESC LIMIT 1",
                (SCOPE, RECEIPT, rid),
            ).fetchone()
            parents = [decision, accepted['point'], last[ref['path']], *(prev or ())]
            event = {
                **desired,
                'proposal': proposal,
                'proposal_point': pin,
                'decision': decision,
                'prepared_ns': time.time_ns(),
            }
            point = Ledger._insert(db, SCOPE, PREPARED, event, parents)
            db.execute('INSERT INTO edit_pending VALUES(?,?,?)', (SCOPE, rid, point))
            return {**event, 'execution': point}

    def finish(self, point, path, observed, *, status, backup=None):
        if status not in ('returned', 'interrupted', 'reconciled'):
            raise ValueError('invalid execution state')
        with self._tx() as db:
            row = db.execute(
                'SELECT ref FROM delta_ledger JOIN edit_pending USING(point,scope) WHERE scope=? AND point=? AND kind=?',
                (SCOPE, point, PREPARED),
            ).fetchone()
            if not row or json.loads(row[0])['path'] != path:
                raise ValueError('unknown pending execution at location')
            ref = json.loads(row[0])
            observation = Ledger._insert(
                db,
                SCOPE,
                'ozagia-observation/1',
                {'observed_sha256': observed, 'time_ns': time.time_ns(), 'status': status},
                [point],
            )
            result = {
                **ref,
                'execution': point,
                'observation': observation,
                'observed_sha256': observed,
                'verified': observed == ref['after'],
                'status': status,
                'backup': backup,
            }
            result['determination'] = (
                'inconclusive' if observed is None else ('matched' if result['verified'] else 'mismatch')
            )
            receipt = Ledger._insert(db, SCOPE, RECEIPT, result, [observation])
            db.execute('DELETE FROM edit_pending WHERE point=?', (point,))
            return {
                'delta_point': receipt,
                **{
                    k: result[k]
                    for k in (
                        'resource_id',
                        'execution',
                        'proposal',
                        'decision',
                        'observation',
                        'observed_sha256',
                        'verified',
                        'determination',
                    )
                },
            }
