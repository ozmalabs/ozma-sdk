# SPDX-License-Identifier: MIT
"""Lease-fenced dispatch for validated delta workflow recipes."""

import json
import sqlite3
from contextlib import closing

from .delta_recipe import dependencies, validate
from .delta_workflow import Workflow


class Dispatch:
    def __init__(self, path, recipe, leases, *, owner, ttl_ns):
        # Snapshot before deriving either identity or execution bindings.
        validate(recipe)
        snapshot = json.loads(json.dumps(recipe, ensure_ascii=False, allow_nan=False))
        digest = validate(snapshot)
        deps = dependencies(snapshot)
        if (
            not callable(getattr(leases, 'acquire', None))
            or not callable(getattr(leases, 'check', None))
            or not callable(getattr(leases, 'release', None))
        ):
            raise TypeError('invalid lease authority')
        if type(owner) is not str or not owner.strip() or type(ttl_ns) is not int or ttl_ns <= 0:
            raise ValueError('invalid lease owner or ttl')
        self._encoded = json.dumps(snapshot, sort_keys=True)
        self.leases, self.owner, self.ttl_ns = leases, owner, ttl_ns
        self.run_id = snapshot['run']
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS delta_dispatch_bindings(run TEXT PRIMARY KEY,digest TEXT NOT NULL)'
            )
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(
                'SELECT digest FROM delta_dispatch_bindings WHERE run=?', (self.run_id,)
            ).fetchone()
            if row is None:
                db.execute('INSERT INTO delta_dispatch_bindings VALUES (?,?)', (self.run_id, digest))
            elif row[0] != digest:
                raise ValueError('delta recipe binding changed')
        self.workflow = Workflow(path, 'dispatch:' + digest, deps)
        self.digest = digest

    @property
    def recipe(self):
        return json.loads(self._encoded)

    def status(self):
        return self.workflow.status()

    def reconcile(self, node, success):
        return self.workflow.reconcile(node, success)

    def run(self, handlers):
        return self._execute(handlers, False)

    def compensate(self, handlers):
        return self._execute(handlers, True)

    def _execute(self, handlers, undo):
        nodes = self.recipe['nodes']
        field = 'compensate' if undo else 'forward'
        if (
            not isinstance(handlers, dict)
            or set(handlers) != {n[field] for n in nodes.values()}
            or not all(callable(h) for h in handlers.values())
        ):
            raise ValueError('expected one handler per operation id')
        wrapped = {}
        for name, node in nodes.items():
            callback = handlers[node[field]]
            scope = node['scope']

            def invoke(scope=scope, callback=callback):
                lease = self.leases.acquire(scope, self.owner, self.ttl_ns)
                try:
                    if (
                        lease.scope != scope
                        or lease.owner != self.owner
                        or self.leases.check(lease) is not True
                    ):
                        raise ValueError('lease lost before operation')
                    result = callback(scope, lease)
                    if type(result) is not bool:
                        raise ValueError('expected explicit operation outcome')
                    if self.leases.check(lease) is not True:
                        raise ValueError('lease lost during operation')
                    return result
                finally:
                    self.leases.release(lease)

            wrapped[name] = invoke
        return self.workflow.compensate(wrapped) if undo else self.workflow.run(wrapped)
