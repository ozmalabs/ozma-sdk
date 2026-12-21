# SPDX-License-Identifier: MIT
"""Rebuild authorized fields and visible dependency edges into a dedicated ledger."""

import json
import os
import sqlite3
from contextlib import closing
from copy import deepcopy

from .delta_ledger import Ledger, _json


class Projection:
    def __init__(self, source, destination, *, policy, scope, allow):
        if not callable(allow) or not all(type(s) is str and s.strip() for s in (policy, scope)):
            raise ValueError('expected versioned policy, target scope and disclosure callback')
        self.source = source if isinstance(source, Ledger) else Ledger(source)
        self.destination = destination if isinstance(destination, Ledger) else Ledger(destination)
        if os.path.samefile(self.source.path, self.destination.path):
            raise ValueError('separate destination required')
        self.policy, self.scope, self.allow = policy, scope, allow

    def project(self):
        with closing(sqlite3.connect(self.destination.path)) as db, db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS disclosure(id INTEGER PRIMARY KEY, identity TEXT, decisions TEXT)'
            )
            db.execute('BEGIN IMMEDIATE')
            identity = _json([self.policy, self.scope])
            old = db.execute('SELECT identity,decisions FROM disclosure WHERE id=1').fetchone()
            if old and old[0] != identity:
                raise ValueError('different disclosure policy')
            decisions = json.loads(old[1]) if old else []
            existing = [r[0] for r in db.execute('SELECT point FROM delta_ledger ORDER BY seq')]
            if len(existing) != sum(entry[1] is not None for entry in decisions):
                raise ValueError('destination is not dedicated to this projection')
            cursor = None
            frontier = {}
            mapping = {}
            index = 0
            while batch := self.source.feed(after=cursor, limit=1000):
                for record in batch:
                    cursor = record['point']
                    fields = self.allow(deepcopy(record))
                    if fields is not None and type(fields) is not dict:
                        raise ValueError('expected safe fields or None')
                    decision = [cursor, _json(fields) if fields is not None else None]
                    if index < len(decisions):
                        if decisions[index] != decision:
                            raise ValueError('source history or disclosure changed')
                    else:
                        decisions.append(decision)
                    index += 1
                    parents = list(dict.fromkeys(p for parent in record['parents'] for p in frontier[parent]))
                    if fields is None:
                        frontier[cursor] = parents
                        continue
                    ordinal = len(mapping)
                    ref = {'fields': fields, 'ordinal': ordinal}
                    point = Ledger._insert(db, self.scope, 'projection', ref, parents)
                    if ordinal < len(existing) and existing[ordinal] != point:
                        raise ValueError('projected history changed')
                    mapping[cursor] = point
                    frontier[cursor] = [point]
            if index != len(decisions) or len(mapping) < len(existing):
                raise ValueError('source truncated')
            db.execute('INSERT OR REPLACE INTO disclosure VALUES (1,?,?)', (identity, _json(decisions)))
            return mapping
