"""Expiring read-only or publish-only credentials for individual workspace bindings."""

import argparse
import hashlib
import os
import secrets
from contextlib import closing
from pathlib import Path

from .delivery import connect, identifier
from .workspace_peer import BindingScope


def issue(root, principal, workspace, surface, binding, ttl, *, publish=False):
    if type(ttl) is not int or not 1 <= ttl <= 86400 or principal == "guest":
        raise ValueError(
            "require an authenticated owner and a lifetime of 1–86400 seconds"
        )
    # Resolve the admitted package and check both surface grants, without any I/O to a peer.
    scope = BindingScope(root, principal, workspace, surface, binding)
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    handle = secrets.token_hex(16)
    with closing(connect(root)) as db:
        db.execute("BEGIN IMMEDIATE")
        scope.authorize()
        if publish:
            from .observations import provision

            provision(db, scope, digest, handle, ttl)
            db.commit()
            return handle, token
        db.execute("""CREATE TABLE IF NOT EXISTS reading_tokens(
            digest TEXT PRIMARY KEY, handle TEXT UNIQUE, name TEXT, workspace TEXT,
            surface TEXT, binding TEXT, pin TEXT, expires INTEGER, source_app TEXT, target_app TEXT)""")
        for event in ("DELETE", "UPDATE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS revoke_reading_token_{event}
                AFTER {event} ON grants BEGIN DELETE FROM reading_tokens WHERE name=OLD.name
                AND OLD.app IN (workspace,source_app,target_app); END""")
        db.execute("DELETE FROM reading_tokens WHERE expires<=unixepoch()")
        db.execute(
            "INSERT INTO reading_tokens VALUES(?,?,?,?,?,?,?,unixepoch()+?,?,?)",
            (
                digest,
                handle,
                principal,
                workspace,
                surface,
                binding,
                scope.pin,
                ttl,
                scope._members[scope.offer["source"]],
                scope._members[surface],
            ),
        )
        db.commit()
    return handle, token


def revoke(root, handle):
    with closing(connect(root)) as db:
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observations'"
        ).fetchone():
            if db.execute(
                "UPDATE observations SET digest=NULL,handle=NULL,expires=0 WHERE handle=?",
                (identifier(handle),),
            ).rowcount:
                return True
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reading_tokens'"
        ).fetchone():
            return False
        return (
            db.execute(
                "DELETE FROM reading_tokens WHERE handle=?", (identifier(handle),)
            ).rowcount
            == 1
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    create = sub.add_parser("issue")
    create.add_argument("root", type=Path)
    for key in ("principal", "workspace", "surface", "binding"):
        create.add_argument("--" + key, required=True)
    create.add_argument("--ttl", required=True, type=int)
    create.add_argument(
        "--publish",
        action="store_true",
        help="Issue a publish-only observation credential instead of a read credential",
    )
    create.add_argument("--output", required=True, type=Path)
    remove = sub.add_parser("revoke")
    remove.add_argument("root", type=Path)
    remove.add_argument("handle")
    args = vars(parser.parse_args())
    if args.pop("action") == "revoke":
        if not revoke(**args):
            parser.error("unknown handle")
        return
    output = args.pop("output")
    handle, token = issue(**args)
    try:
        with os.fdopen(
            os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as file:
            file.write(token + "\n")
    except BaseException:
        revoke(args["root"], handle)
        raise
    print(handle)


if __name__ == "__main__":
    main()
