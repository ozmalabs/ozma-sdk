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
def _transaction(root, principal, workspace, binding, *, write=True):
    with closing(connect(root)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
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
    with _transaction(root, principal, workspace, binding) as (db, key, policy, now):
        row = db.execute(
            f"SELECT id,attempt FROM maintenance_jobs WHERE {_KEY} AND state='pending' AND available<=? ORDER BY available,id LIMIT 1",
            (*key, now),
        ).fetchone()
        if row is None:
            return None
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


def _record(scope, pin, ident, outcome, digest):
    if (
        type(ident) is not int
        or not 0 < ident < 2**63
        or outcome not in ("completed", "retry", "failed")
    ):
        raise ValueError("invalid job or outcome")
    with _transaction(*scope) as (db, key, policy, now):
        if pin != key[-1]:
            raise PermissionError("stale pin")
        target = (*key, ident)
        where = _KEY + " AND id=?"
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
        return dict(
            db.execute(
                f"SELECT {_FIELDS} FROM maintenance_jobs WHERE {where}", target
            ).fetchone()
        )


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
