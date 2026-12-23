# SPDX-License-Identifier: MIT
"""Host-controlled, durable reservations of exclusive account resources."""

import os
import re
import sqlite3
import stat
import tempfile
import threading
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from .delta_ledger import _json

KIND = "org.ozma.account-leases/1"
MAX = 9007199254740991
_publisher_paths = set()
_publisher_guard = threading.Lock()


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
        publication_path=None,
    ):
        self.path = Path(path).resolve()
        self.publication_path = None
        self._publication_lock = None
        self._publication_mutex = threading.RLock()
        self._publisher_pid = os.getpid()
        self._published_identity = None
        if publication_path is not None:
            target = Path(publication_path)
            _require(target.is_absolute())
            self._safe_path(target)
            self.publication_path = target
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
        if self.publication_path is not None:
            import fcntl

            try:
                self._publication_lock = os.open(
                    str(self.publication_path) + ".lock",
                    os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                )
                fcntl.flock(self._publication_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                info = os.fstat(self._publication_lock)
                _require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == os.geteuid()
                    and info.st_nlink == 1
                    and not info.st_mode & 0o077
                )
            except OSError as error:
                if self._publication_lock is not None:
                    os.close(self._publication_lock)
                    self._publication_lock = None
                raise PermissionError(
                    "account lease publisher already active"
                ) from error
        try:
            if self.publication_path is not None:
                self._check_target(self.publication_path)
            self._initialize(initialize)
            if self.publication_path is not None:
                self.publish(self.publication_path)
        except Exception:
            self.close()
            raise

    def _safe_path(self, path):
        _require(path.is_absolute() and path.resolve() == path)
        _require(
            path
            not in {
                Path(str(self.path) + suffix)
                for suffix in ("", "-wal", "-shm", "-journal")
            }
        )
        parent = path.parent.stat()
        _require(parent.st_uid == os.geteuid() and not parent.st_mode & 0o022)

    def _initialize(self, initialize):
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
        _require(self.publication_path is None or self._publisher_pid == os.getpid())
        _require(self.publication_path is None or self._publication_lock is not None)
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
        with self._publication_mutex:
            _require(self.publication_path is None or path == self.publication_path)
            try:
                self._safe_path(path)
                self._publish_locked(path)
            except Exception:
                self._withdraw_publication()
                raise

    def _publish_locked(self, path):
        with closing(self._connect()) as db:
            _, now, revision = self._begin(db)
            self._check_target(path)
            data = _json(self._snapshot(db, now, revision)).encode()
            _require(len(data) <= 8 * 1024 * 1024)
            fd, name = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                info = os.stat(name, follow_symlinks=False)
                os.replace(name, path)
                self._published_identity = (info.st_dev, info.st_ino)
                directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                db.commit()
            finally:
                Path(name).unlink(missing_ok=True)

    def publisher(self, *, interval=30):
        """Create an explicit context-managed publication refresher."""
        _require(type(interval) in (int, float) and 0 < interval <= 30)
        _require(self.publication_path is not None)
        return _Publisher(self, interval)

    def _check_target(self, path):
        try:
            info = os.stat(path, follow_symlinks=False)
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            _require(self._published_identity == (info.st_dev, info.st_ino))
        except FileNotFoundError:
            return

    def _withdraw_publication(self):
        if self._publisher_pid != os.getpid():
            return
        if self.publication_path is None or self._published_identity is None:
            return
        try:
            info = os.stat(self.publication_path, follow_symlinks=False)
            if (info.st_dev, info.st_ino) == self._published_identity:
                self.publication_path.unlink()
        except FileNotFoundError:
            return
        finally:
            self._published_identity = None

    def close(self):
        with self._publication_mutex:
            try:
                self._withdraw_publication()
            finally:
                if self._publication_lock is not None:
                    os.close(self._publication_lock)
                    self._publication_lock = None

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
            except Exception:
                self._refuse(db)
                raise
        if self.publication_path is not None:
            self.publish(self.publication_path)
        return result

    def renew(self, resource, generation, *, ttl_ms):
        resource, generation = _id(resource), _positive(generation)
        _positive(ttl_ms)
        with closing(self._connect()) as db:
            _actor, now, revision = self._begin(db)
            try:
                row = db.execute(
                    "SELECT account,generation,valid_from,expires_at FROM account_current WHERE resource=?",
                    (resource,),
                ).fetchone()
                _require(row is not None and row[1] == generation)
                _require(row[3] is not None and now < row[3])
                new_end = _positive(now + ttl_ms)
                _require(new_end > row[3])
                _require(
                    self.authenticate() == _actor
                    and self.may_manage(_actor) is True
                    and self.stopped() is False
                )
                final = _positive(self.clock())
                _require(final >= now)
                db.execute("UPDATE account_meta SET observed=? WHERE id=1", (final,))
                # Keep the last trusted observation even on boundary refusal.
                db.execute("RELEASE effect")
                db.execute("SAVEPOINT effect")
                _require(final < row[3])
                revision = _positive(revision + 1)
                db.execute(
                    "UPDATE account_current SET expires_at=? WHERE resource=? AND generation=?",
                    (new_end, resource, generation),
                )
                db.execute("UPDATE account_meta SET revision=? WHERE id=1", (revision,))
                result = self._snapshot(db, final, revision)
                db.commit()
            except Exception:
                self._refuse(db)
                raise
        if self.publication_path is not None:
            self.publish(self.publication_path)
        return result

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
            except Exception:
                self._refuse(db)
                raise
        if self.publication_path is not None:
            self.publish(self.publication_path)
        return result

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


class _Publisher:
    def __init__(self, authority, interval):
        self.authority, self.interval = authority, interval
        self.stop_event = threading.Event()
        self.thread = None
        self.failure = None
        self.path = authority.publication_path

    def __enter__(self):
        key = str(self.path)
        with _publisher_guard:
            _require(key not in _publisher_paths)
            _publisher_paths.add(key)
        try:
            self.authority.publish(self.path)
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
            return self
        except Exception:
            self.authority.close()
            with _publisher_guard:
                _publisher_paths.discard(key)
            raise

    def _run(self):
        while not self.stop_event.wait(self.interval):
            try:
                self.authority.publish(self.path)
            except Exception as error:  # noqa: BLE001 - host callbacks may raise arbitrary errors
                self.failure = error
                self.authority.close()
                return

    def __exit__(self, *_):
        self.stop_event.set()
        self.thread.join()
        try:
            self.authority.close()
        finally:
            with _publisher_guard:
                _publisher_paths.discard(str(self.path))
