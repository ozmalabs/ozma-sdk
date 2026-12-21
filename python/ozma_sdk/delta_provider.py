# SPDX-License-Identifier: MIT
"""Approved provider execution adapters for Takeover handlers."""

import hashlib
import sqlite3
from contextlib import closing


def deployment_scale(leases, client, namespace, name, *, uid, version, replicas):
    def perform(scope, lease):
        if scope != uid or lease.scope != uid:
            raise ValueError('deployment scope mismatch')
        client.scale(
            namespace,
            name,
            uid=uid,
            version=version,
            replicas=replicas,
            fence=lease.fence,
            before_patch=lambda: leases.check(lease),
        )
        result = client.read(namespace, name)
        if (
            result['metadata']['uid'] != uid
            or result['spec']['replicas'] != replicas
            or result['metadata']['annotations']['ozma.dev/fence'] != str(lease.fence)
        ):
            raise RuntimeError('scale confirmation failed')
        return True

    return perform


def approved_apply(leases, journal, approval, artifact, *, actor, execute, observe, on_receipt=None):
    """Require reviewed bytes and a current grant at dispatch. Provider owns state locking."""
    artifact = bytes(artifact)

    def perform(scope, lease):
        if scope != journal.scope or lease.scope != scope:
            raise ValueError('provider scope mismatch')

        def checked(data):
            if leases.check(lease) is not True:
                raise ValueError('grant lost')
            return execute(data)

        receipt = journal.apply(approval, artifact, actor=actor, execute=checked, observe=observe)
        if receipt['exit'] != 0 or not receipt['verified'] or not receipt['converged']:
            raise RuntimeError('provider requires reconciliation')
        if on_receipt is not None:
            on_receipt(receipt)
        return True

    return perform


class FencedBlob:
    """One SQLite object per scope. Compare generation and highest accepted fence at write time."""

    def __init__(self, path, leases):
        self.path, self.leases = path, leases
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS fenced_blob(scope TEXT PRIMARY KEY,version INTEGER,fence INTEGER,body BLOB)'
            )

    def read(self, scope):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT version,body FROM fenced_blob WHERE scope=?', (scope,)).fetchone() or (
                0,
                None,
            )

    def put(self, scope, expected, body, lease):
        if type(body) is not bytes or lease.scope != scope or type(expected) is not int or expected < 0:
            raise ValueError('invalid object mutation')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            version, fence = db.execute(
                'SELECT version,fence FROM fenced_blob WHERE scope=?', (scope,)
            ).fetchone() or (0, 0)
            if version != expected or lease.fence <= fence or self.leases.check(lease) is not True:
                raise ValueError('stale object or fence')
            db.execute(
                'INSERT OR REPLACE INTO fenced_blob VALUES (?,?,?,?)', (scope, version + 1, lease.fence, body)
            )
            if db.execute('SELECT version,body FROM fenced_blob WHERE scope=?', (scope,)).fetchone() != (
                expected + 1,
                body,
            ):
                raise RuntimeError('object changed before verification')
        return expected + 1, hashlib.sha256(body).hexdigest()
