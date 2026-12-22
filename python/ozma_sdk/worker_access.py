"""Operator-local issuance and revocation of maintenance worker credentials."""

import argparse
from contextlib import closing
import hashlib
from pathlib import Path
import re
import secrets


def _configure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS worker_recovery(
        handle TEXT PRIMARY KEY, sequence INTEGER NOT NULL, digest TEXT NOT NULL,
        job INTEGER, outcome TEXT, receipt TEXT) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS worker_credentials(
      name TEXT,workspace TEXT,pin TEXT,binding TEXT,worker TEXT,handle TEXT UNIQUE,
      digest TEXT UNIQUE,expires INTEGER,
      PRIMARY KEY(name,workspace,pin,binding,worker)) WITHOUT ROWID""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS prune_worker_recovery AFTER DELETE ON worker_credentials BEGIN
        DELETE FROM worker_recovery WHERE handle=OLD.handle; END""")
    db.execute("""CREATE TABLE IF NOT EXISTS worker_leases(
      name TEXT,workspace TEXT,pin TEXT,binding TEXT,id INTEGER,handle TEXT,worker TEXT,
      PRIMARY KEY(name,workspace,pin,binding,id)) WITHOUT ROWID""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS prune_worker_leases AFTER DELETE ON maintenance_jobs BEGIN
      DELETE FROM worker_leases WHERE name=OLD.name AND workspace=OLD.workspace AND pin=OLD.pin
      AND binding=OLD.binding AND id=OLD.id; END""")
    # A revoked response grant or lost underlying authority permanently invalidates credentials.
    for event in ("DELETE", "UPDATE"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS withdraw_worker_response_{event}
          AFTER {event} ON incident_response_grants BEGIN
          DELETE FROM worker_credentials WHERE name=OLD.name AND workspace=OLD.workspace
            AND pin=OLD.pin AND binding=OLD.binding; END""")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS withdraw_worker_grant_{event}
          AFTER {event} ON grants BEGIN
          DELETE FROM worker_credentials WHERE name=OLD.name AND EXISTS(
            SELECT 1 FROM incident_policy p WHERE p.workspace=worker_credentials.workspace
              AND p.pin=worker_credentials.pin AND p.binding=worker_credentials.binding
              AND OLD.app IN(p.workspace,p.source_app,p.target_app)); END""")


def issue(root, principal, workspace, binding, worker, ttl):
    """Return a one-time (handle, secret) for a currently authorized worker."""
    from .delivery import connect

    if not isinstance(worker, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", worker):
        raise ValueError("invalid worker id")
    if type(ttl) is not int or not 1 <= ttl <= 86400:
        raise ValueError("ttl must be an integer from 1 to 86400")
    with closing(connect(Path(root))) as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='maintenance_allowed'"
        ).fetchone():
            raise PermissionError("no maintenance queue")
        _configure(db)
        scope = db.execute(
            """SELECT pin FROM maintenance_allowed
          WHERE name=? AND workspace=? AND binding=?""",
            (principal, workspace, binding),
        ).fetchone()
        if scope is None:
            raise PermissionError("missing current maintenance authorization")
        pin = scope[0]
        now = db.execute("SELECT unixepoch()").fetchone()[0]
        db.execute(
            "DELETE FROM worker_credentials WHERE name=? AND workspace=? AND pin=? AND binding=? AND expires<=?",
            (principal, workspace, pin, binding, now),
        )
        count = db.execute(
            """SELECT count(*) FROM worker_credentials
          WHERE name=? AND workspace=? AND pin=? AND binding=? AND expires>?""",
            (principal, workspace, pin, binding, now),
        ).fetchone()[0]
        if count >= 16:
            raise ValueError("worker credential limit reached")
        if db.execute(
            """SELECT 1 FROM worker_credentials WHERE name=? AND workspace=?
          AND pin=? AND binding=? AND worker=? AND expires>?""",
            (principal, workspace, pin, binding, worker, now),
        ).fetchone():
            raise ValueError("active credential already exists for worker")
        handle, secret = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        db.execute(
            """INSERT INTO worker_credentials
          (name,workspace,pin,binding,worker,handle,digest,expires) VALUES(?,?,?,?,?,?,?,?)""",
            (
                principal,
                workspace,
                pin,
                binding,
                worker,
                handle,
                hashlib.sha256(secret.encode("ascii")).hexdigest(),
                now + ttl,
            ),
        )
        db.commit()
        return handle, secret


def revoke(root, handle):
    """Permanently revoke a credential by its opaque handle."""
    from .delivery import connect

    with closing(connect(Path(root))) as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='worker_credentials'"
        ).fetchone():
            return False
        changed = db.execute(
            "DELETE FROM worker_credentials WHERE handle=?", (handle,)
        ).rowcount
        db.commit()
        return bool(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("issue", "revoke"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--handle")
    parser.add_argument("--principal")
    parser.add_argument("--workspace")
    parser.add_argument("--binding")
    parser.add_argument("--worker")
    parser.add_argument("--ttl", type=int, default=3600)
    args = parser.parse_args()
    if args.action == "revoke":
        if not args.handle:
            parser.error("revoke requires --handle")
        print("revoked" if revoke(args.root, args.handle) else "not found")
    else:
        if not all((args.principal, args.workspace, args.binding, args.worker)):
            parser.error(
                "issue requires --principal, --workspace, --binding, and --worker"
            )
        handle, secret = issue(
            args.root,
            args.principal,
            args.workspace,
            args.binding,
            args.worker,
            args.ttl,
        )
        print(f"handle: {handle}\nsecret: {secret}")


if __name__ == "__main__":
    main()
