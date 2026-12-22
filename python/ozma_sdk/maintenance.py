"""Trusted local operator commands for bounded maintenance leases."""

import argparse
import hashlib
import json
import secrets
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .delivery import connect

_KEY = "name=? AND workspace=? AND binding=? AND pin=?"
_FIELDS = "id,pin,state,attempt,deadline,available,finished"


@contextmanager
def _transaction(root, principal, workspace, binding, *, write=True, remote=None):
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        if remote is not None:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='worker_credentials'"
            ).fetchone():
                raise PermissionError("unknown worker")
            credential = db.execute(
                """SELECT name,workspace,binding,pin,handle,worker FROM worker_credentials
                JOIN maintenance_allowed USING(name,workspace,pin,binding)
                WHERE digest=? AND expires>unixepoch()""",
                (remote["digest"],),
            ).fetchone()
            if not credential:
                raise PermissionError("unknown worker")
            principal, workspace, binding = credential[:3]
            remote.update(dict(credential))
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='maintenance_jobs'"
        ).fetchone():
            raise PermissionError("no queue configured")
        scope = (principal, workspace, binding)
        view = (
            "maintenance_allowed"
            if write
            else "maintenance_scope JOIN maintenance_limits USING(workspace,pin,binding)"
        )
        policy = db.execute(
            f"SELECT pin,lease_ms,max_attempts,retry_ms FROM {view} WHERE name=? AND workspace=? AND binding=?",
            scope,
        ).fetchone()
        if not policy:
            raise PermissionError("missing maintenance authority")
        key = (*scope, policy["pin"])
        now = time.time_ns() // 1_000_000
        db.execute(
            f"UPDATE maintenance_jobs SET state='unknown',token=NULL,deadline=NULL WHERE {_KEY} AND state='running' AND deadline<=?",
            (*key, now),
        )
        yield db, key, policy, now
        db.commit()


def jobs(root, principal, workspace, binding):
    with _transaction(root, principal, workspace, binding, write=False) as (
        db,
        key,
        _,
        _now,
    ):
        return [
            dict(r)
            for r in db.execute(
                f"SELECT {_FIELDS} FROM maintenance_jobs WHERE {_KEY} ORDER BY id", key
            )
        ]


def claim(root, principal, workspace, binding):
    return _claim((root, principal, workspace, binding))


def _claim(scope, remote=None, sequence=None, token=None):
    with _transaction(*scope, remote=remote) as (db, key, policy, now):
        if sequence is not None:
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            replay, lease = _recover_claim(
                db, key, remote["handle"], sequence, token, digest
            )
            if replay:
                return lease
        row = db.execute(
            f"SELECT id,attempt FROM maintenance_jobs WHERE {_KEY} AND state='pending' AND available<=? ORDER BY available,id LIMIT 1",
            (*key, now),
        ).fetchone()
        if sequence is not None:
            db.execute(
                "INSERT OR REPLACE INTO worker_recovery(handle,sequence,digest,job) VALUES(?,?,?,?)",
                (remote["handle"], sequence, digest, row["id"] if row else None),
            )
        if row is None:
            return None
        if remote is not None:
            db.execute(
                """INSERT OR REPLACE INTO worker_leases(name,workspace,binding,pin,id,handle,worker)
                VALUES(?,?,?,?,?,?,?)""",
                (*key, row["id"], remote["handle"], remote["worker"]),
            )
        elif db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='worker_leases'"
        ).fetchone():
            db.execute(
                f"DELETE FROM worker_leases WHERE {_KEY} AND id=?", (*key, row["id"])
            )
        if sequence is None:
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
        deadline = now + policy["lease_ms"]
        db.execute(
            f"UPDATE maintenance_jobs SET state='running',attempt=attempt+1,token=?,deadline=? WHERE {_KEY} AND id=?",
            (digest, deadline, *key, row["id"]),
        )
        return dict(
            id=row["id"],
            pin=key[-1],
            token=token,
            deadline=deadline,
            attempt=row["attempt"] + 1,
        )


def _recover_claim(db, key, handle, sequence, token, digest):
    """Return (replayed, lease); an empty poll is also a committed result."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='worker_recovery'"
    ).fetchone():
        raise PermissionError("sequenced worker recovery is not configured")
    saved = db.execute(
        "SELECT sequence,digest,job FROM worker_recovery WHERE handle=?", (handle,)
    ).fetchone()
    last = saved["sequence"] if saved else 0
    replay = sequence == last
    if sequence not in (last, last + 1) or (
        saved and secrets.compare_digest(saved["digest"], digest) != replay
    ):
        raise ValueError("conflicting claim")
    if not saved or saved["job"] is None:
        return replay, None
    live = db.execute(
        f"""SELECT id,pin,deadline,attempt FROM maintenance_jobs JOIN worker_leases
        USING(name,workspace,binding,pin,id) WHERE {_KEY} AND id=? AND state='running' AND token=? AND handle=?""",
        (*key, saved["job"], saved["digest"], handle),
    ).fetchone()
    if bool(live) != replay:
        raise ValueError("lease conflict")
    return replay, dict(live, token=token) if live else None


def _record(scope, pin, ident, outcome, digest, remote=None):
    if (
        type(ident) is not int
        or not 0 < ident < 2**63
        or outcome not in ("completed", "retry", "failed")
    ):
        raise ValueError("invalid job or outcome")
    with _transaction(*scope, remote=remote) as (db, key, policy, now):
        if pin != key[-1]:
            if remote is not None:
                raise ValueError("stale pin")
            raise PermissionError("stale pin")
        target = (*key, ident)
        where = _KEY + " AND id=?"
        recovery = None
        if (
            remote is not None
            and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='worker_recovery'"
            ).fetchone()
        ):
            recovery = db.execute(
                "SELECT outcome,receipt FROM worker_recovery WHERE handle=? AND job=? AND digest=?",
                (remote["handle"], ident, digest),
            ).fetchone()
            if recovery is not None and recovery["receipt"] is not None:
                if recovery["outcome"] != outcome:
                    raise ValueError("conflicting finish outcome")
                return json.loads(recovery["receipt"])
        if (
            remote is not None
            and not db.execute(
                f"SELECT 1 FROM worker_leases WHERE {where} AND handle=?",
                (*target, remote["handle"]),
            ).fetchone()
        ):
            raise ValueError("wrong worker")
        if (
            remote is None
            and digest is not None
            and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='worker_leases'"
            ).fetchone()
            and db.execute(
                f"SELECT 1 FROM worker_leases WHERE {where}", target
            ).fetchone()
        ):
            raise ValueError("worker credential required")
        row = db.execute(
            f"SELECT {_FIELDS},token FROM maintenance_jobs WHERE {where}", target
        ).fetchone()
        if row is None:
            raise ValueError("stale job")
        if digest is None:
            if row["state"] != "unknown":
                raise ValueError("resolve only unknown jobs")
        elif (
            not secrets.compare_digest(row["token"] or "", digest)
            or row["state"] != "running"
        ):
            if row["state"] == outcome == "completed" and secrets.compare_digest(
                row["token"] or "", digest
            ):
                return {k: row[k] for k in row.keys() if k != "token"}
            # Preserve deadline expiry even when rejecting a late result.
            db.commit()
            raise ValueError("stale or expired lease")
        retry = outcome == "retry" and row["attempt"] < policy["max_attempts"]
        state = (
            "pending" if retry else "completed" if outcome == "completed" else "failed"
        )
        available = now + policy["retry_ms"] if retry else row["available"]
        db.execute(
            f"UPDATE maintenance_jobs SET state=?,available=?,finished=?,token=?,deadline=NULL WHERE {where}",
            (
                state,
                available,
                None if retry else now,
                digest if state == "completed" else None,
                *target,
            ),
        )
        result = dict(
            db.execute(
                f"SELECT {_FIELDS} FROM maintenance_jobs WHERE {where}", target
            ).fetchone()
        )
        if remote is not None and recovery is not None:
            receipt = json.dumps(result, separators=(",", ":"))
            db.execute(
                "UPDATE worker_recovery SET outcome=?,receipt=? WHERE handle=? AND job=? AND digest=?",
                (outcome, receipt, remote["handle"], ident, digest),
            )
        return result


def finish(root, principal, workspace, binding, pin, ident, token, outcome):
    if not isinstance(token, str) or not token:
        raise ValueError("missing lease token")
    return _record(
        (root, principal, workspace, binding),
        pin,
        ident,
        outcome,
        hashlib.sha256(token.encode()).hexdigest(),
    )


def resolve(root, principal, workspace, binding, pin, ident, outcome):
    """After independent reconciliation, record the outcome of an unknown attempt."""
    return _record((root, principal, workspace, binding), pin, ident, outcome, None)


def delegated(root, secret, command, data):
    from .observations import PublicationError

    remote = {"digest": hashlib.sha256(secret.encode()).hexdigest()}
    scope = (root, None, None, None)
    if command == "claim":
        sequenced = (
            isinstance(data, dict)
            and set(data) == {"sequence", "token"}
            and type(data["sequence"]) is int
            and 1 <= data["sequence"] <= 2**53 - 1
            and isinstance(data["token"], str)
            and len(data["token"]) == 43
            and all(
                c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
                for c in data["token"]
            )
        )
        if data != {} and not sequenced:
            raise PublicationError(400)
    elif (
        command != "finish"
        or not isinstance(data, dict)
        or set(data) != {"pin", "id", "token", "outcome"}
        or type(data["id"]) is not int
        or not 0 < data["id"] < 2**63
        or not isinstance(data["pin"], str)
        or not isinstance(data["token"], str)
        or not data["token"]
        or data["outcome"] not in ("completed", "retry", "failed")
    ):
        raise PublicationError(400)
    try:
        if command == "claim":
            result = (
                _claim(scope, remote, data["sequence"], data["token"])
                if data != {}
                else _claim(scope, remote)
            )
        else:
            result = _record(
                scope,
                data["pin"],
                data["id"],
                data["outcome"],
                hashlib.sha256(data["token"].encode()).hexdigest(),
                remote,
            )
    except PermissionError as exc:
        raise PublicationError(403) from exc
    except ValueError as exc:
        raise PublicationError(409) from exc
    except sqlite3.Error as exc:
        raise PublicationError(503) from exc
    if result is not None:
        result["worker"] = remote["worker"]
    return remote["name"], remote["workspace"], remote["pin"], result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    for arg in ("principal", "workspace", "binding"):
        parser.add_argument("--" + arg, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("jobs")
    sub.add_parser("claim")
    for command in ("finish", "resolve"):
        child = sub.add_parser(command)
        child.add_argument("pin")
        child.add_argument("ident", type=int)
        child.add_argument("outcome", choices=("completed", "retry", "failed"))
    args = parser.parse_args()
    scope = (args.root, args.principal, args.workspace, args.binding)
    try:
        if args.command == "jobs":
            result = jobs(*scope)
        elif args.command == "claim":
            result = claim(*scope)
        elif args.command == "finish":
            result = finish(
                *scope,
                args.pin,
                args.ident,
                sys.stdin.readline(128).strip(),
                args.outcome,
            )
        else:
            result = resolve(*scope, args.pin, args.ident, args.outcome)
    except (ValueError, PermissionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
