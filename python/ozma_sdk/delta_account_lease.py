# SPDX-License-Identifier: MIT
"""Host-controlled, durable reservations of exclusive account resources."""

import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from .delta_ledger import _json

KIND = "org.ozma.account-leases/1"
MAX = 9007199254740991


def _require(value):
    if not value:
        raise PermissionError("account lease unavailable")


def _id(value):
    _require(type(value) is str and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value))
    return value


def _positive(value):
    _require(type(value) is int and 0 < value <= MAX)
    return value


class AccountLeases:
    """SQLite authority for one immutable host resource/role policy.

    Construct with ``initialize=True`` only for a new authority; reopening an
    existing authority requires ``initialize=False`` and identical policy.
    Callbacks execute under SQLite's write lock and must not re-enter this DB.
    """

    def __init__(
        self,
        path,
        *,
        resources,
        roles,
        conflicts=(),
        authenticate,
        may_manage,
        stopped,
        clock=lambda: time.time_ns() // 1000000,
        initialize=False,
    ):
        self.path = Path(path).resolve()
        _require(type(initialize) is bool)
        self.resources = self._unique(resources)
        _require(type(roles) is dict and bool(roles))
        self.roles = {}
        for role, operations in roles.items():
            _id(role)
            self.roles[role] = self._unique(operations)
        _require(type(conflicts) in (list, tuple))
        pairs = []
        for pair in conflicts:
            _require(type(pair) in (list, tuple) and len(pair) == 2)
            a, b = map(_id, pair)
            _require(a != b and a in self.roles and b in self.roles)
            pairs.append(sorted((a, b)))
        _require(len(set(map(tuple, pairs))) == len(pairs))
        self.conflicts = sorted(pairs)
        self.policy = _json([self.resources, self.roles, self.conflicts])
        self.authenticate, self.may_manage = authenticate, may_manage
        self.stopped, self.clock = stopped, clock
        if initialize:
            _require(
                self.stopped() is False
                and self.may_manage(_id(self.authenticate())) is True
            )
            _require(not self.path.exists())
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            if initialize:
                db.execute(
                    "CREATE TABLE account_meta(id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL, revision INTEGER NOT NULL, observed INTEGER NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE account_current(resource TEXT PRIMARY KEY, account TEXT NOT NULL, role TEXT NOT NULL, generation INTEGER NOT NULL, valid_from INTEGER NOT NULL, expires_at INTEGER)"
                )
                now = _positive(self.clock())
                db.execute(
                    "INSERT INTO account_meta VALUES(1,?,1,?)", (self.policy, now)
                )
            else:
                row = db.execute(
                    "SELECT policy FROM account_meta WHERE id=1"
                ).fetchone()
                _require(row is not None and row[0] == self.policy)
            db.commit()

    @staticmethod
    def _unique(values):
        _require(type(values) in (list, tuple) and bool(values))
        result = [_id(x) for x in values]
        _require(len(result) == len(set(result)))
        return result

    def _connect(self):
        return sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=30
        )

    def _begin(self, db, *, manage=True):
        db.execute("BEGIN IMMEDIATE")
        _require(self.stopped() is False)
        account = _id(self.authenticate())
        if manage:
            _require(self.may_manage(account) is True)
        _require(self.stopped() is False)
        _require(_json([self.resources, self.roles, self.conflicts]) == self.policy)
        now = _positive(self.clock())
        row = db.execute(
            "SELECT policy,revision,observed FROM account_meta WHERE id=1"
        ).fetchone()
        _require(row is not None and row[0] == self.policy and now >= row[2])
        db.execute("UPDATE account_meta SET observed=? WHERE id=1", (now,))
        db.execute("SAVEPOINT effect")
        return account, now, _positive(row[1])

    @staticmethod
    def _refuse(db):
        db.execute("ROLLBACK TO effect")
        db.commit()

    def _snapshot(self, db, now, revision):
        rows = db.execute(
            "SELECT account,resource,role,generation,valid_from,expires_at FROM account_current ORDER BY resource"
        ).fetchall()
        leases = []
        active = []
        for account, resource, role, generation, start, end in rows:
            if end is not None and end <= now:
                continue
            active.append((account, role))
            leases.append(
                {
                    "account": account,
                    "resource": resource,
                    "role": role,
                    "generation": generation,
                    "validFrom": start,
                    "expiresAt": end,
                }
            )
        # Conflicts are account-wide, while reservations remain resource-exclusive.
        for i, (account, role) in enumerate(active):
            _require(
                not any(
                    a == account
                    and tuple(sorted((role, other))) in map(tuple, self.conflicts)
                    for a, other in active[i + 1 :]
                )
            )
        return {
            "kind": KIND,
            "scope": "host",
            "revision": revision,
            "observedAt": now,
            "resources": list(self.resources),
            "roles": deepcopy(self.roles),
            "conflicts": deepcopy(self.conflicts),
            "leases": leases,
        }

    def snapshot(self):
        with closing(self._connect()) as db:
            _account, now, revision = self._begin(db)
            try:
                result = self._snapshot(db, now, revision)
                db.commit()
                return result
            except Exception:
                self._refuse(db)
                raise

    def available(self):
        snapshot = self.snapshot()
        taken = {lease["resource"] for lease in snapshot["leases"]}
        return [resource for resource in snapshot["resources"] if resource not in taken]

    def publish(self, path):
        """Atomically publish to a trusted host directory under the writer lock."""
        path = Path(path)
        _require(path.resolve() != self.path)
        with closing(self._connect()) as db:
            _, now, revision = self._begin(db)
            data = _json(self._snapshot(db, now, revision)).encode()
            _require(len(data) <= 8 * 1024 * 1024)
            fd, name = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(name, path)
                directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                db.commit()
            finally:
                Path(name).unlink(missing_ok=True)

    def grant(self, account, resource, role, *, ttl_ms=None):
        account, resource, role = _id(account), _id(resource), _id(role)
        _require(resource in self.resources and role in self.roles)
        if ttl_ms is not None:
            _positive(ttl_ms)
        with closing(self._connect()) as db:
            _actor, now, revision = self._begin(db)
            try:
                db.execute(
                    "DELETE FROM account_current WHERE expires_at IS NOT NULL AND expires_at<=?",
                    (now,),
                )
                _require(
                    not db.execute(
                        "SELECT 1 FROM account_current WHERE resource=?", (resource,)
                    ).fetchone()
                )
                active = db.execute(
                    "SELECT role FROM account_current WHERE account=?", (account,)
                ).fetchall()
                for (other,) in active:
                    _require(
                        tuple(sorted((role, other))) not in map(tuple, self.conflicts)
                    )
                revision = _positive(revision + 1)
                end = None if ttl_ms is None else _positive(now + ttl_ms)
                _require(end is None or end > now)
                db.execute(
                    "INSERT INTO account_current VALUES(?,?,?,?,?,?)",
                    (resource, account, role, revision, now, end),
                )
                db.execute("UPDATE account_meta SET revision=? WHERE id=1", (revision,))
                result = self._snapshot(db, now, revision)
                db.commit()
                return result
            except Exception:
                self._refuse(db)
                raise

    def revoke(self, resource, generation):
        resource, generation = _id(resource), _positive(generation)
        with closing(self._connect()) as db:
            _actor, now, revision = self._begin(db)
            try:
                row = db.execute(
                    "SELECT account,generation FROM account_current WHERE resource=?",
                    (resource,),
                ).fetchone()
                _require(row is not None and row[1] == generation)
                db.execute(
                    "DELETE FROM account_current WHERE resource=? AND generation=?",
                    (resource, generation),
                )
                revision = _positive(revision + 1)
                db.execute("UPDATE account_meta SET revision=? WHERE id=1", (revision,))
                result = self._snapshot(db, now, revision)
                db.commit()
                return result
            except Exception:
                self._refuse(db)
                raise

    def fenced(self, lease, operation, callback):
        _require(type(lease) is dict and type(operation) is str)
        with closing(self._connect()) as db:
            actor, now, revision = self._begin(db, manage=False)
            try:
                row = db.execute(
                    "SELECT account,resource,role,generation,valid_from,expires_at FROM account_current WHERE resource=?",
                    (lease.get("resource"),),
                ).fetchone()
                _require(row is not None)
                account, resource, role, generation, start, end = row
                expected = {
                    "account": account,
                    "resource": resource,
                    "role": role,
                    "generation": generation,
                    "validFrom": start,
                    "expiresAt": end,
                }
                _require(
                    _json(lease) == _json(expected)
                    and actor == account
                    and operation in self.roles[role]
                    and now >= start
                    and (end is None or now < end)
                )
                _require(self.authenticate() == actor and self.stopped() is False)
                final = _positive(self.clock())
                _require(final >= now)
                db.execute("UPDATE account_meta SET observed=? WHERE id=1", (final,))
                db.execute("RELEASE effect")
                db.execute("SAVEPOINT effect")
                _require(end is None or final < end)
                result = callback(generation, revision)
                db.commit()
                return result
            except Exception:
                self._refuse(db)
                raise
