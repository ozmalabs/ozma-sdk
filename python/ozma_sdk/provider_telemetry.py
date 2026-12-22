"""Publish bounded provider-ledger telemetry through explicitly granted bindings."""

import argparse
import json
import os
import sqlite3
import stat
import time
import hashlib
from .provider_service import _private_path
from contextlib import closing
from pathlib import Path

from . import observations


def _private_json(path):
    path = Path(path)
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or info.st_size > 4096
        ):
            raise PermissionError("private publication-token file required")
        with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as stream:
            return json.load(stream)
    finally:
        os.close(fd)


def metrics(ledger):
    """Return current used slots, free slots, and on-disk database bytes."""
    if not Path(ledger).is_file():
        raise ValueError("missing ledger")
    with closing(
        sqlite3.connect(
            _private_path(ledger).absolute().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "provider_credentials" not in tables or "provider_quorum" in tables:
            raise ValueError("not a provider ledger")
        capacity = db.execute(
            "SELECT value FROM maintenance_metadata WHERE key='remote_capacity'"
        ).fetchone()
        if capacity is None:
            raise ValueError("provider ledger has no fixed capacity")
        capacity = int(capacity[0])
        used = db.execute("SELECT count(*) FROM maintenance_requests").fetchone()[0]
        cancellations = db.execute(
            "SELECT count(*) FROM maintenance_requests WHERE json_extract(receipt,'$.status')='cancelled'"
        ).fetchone()[0]
        credentials = db.execute(
            "SELECT count(*) FROM provider_credentials WHERE expires>unixepoch()"
        ).fetchone()[0]
        retired = (
            "provider_handoff" in tables
            and db.execute(
                "SELECT 1 FROM provider_handoff WHERE direction='retired'"
            ).fetchone()
            is not None
        )
    return {
        "used-slots": used,
        "remaining-slots": max(0, capacity - used),
        "database-bytes": Path(ledger).stat().st_size,
        "active-credentials": credentials,
        "cancellations": cancellations,
        "retired": int(retired),
    }


def publish(ledger, root, token_file):
    """Publish metric values to host-issued publisher tokens; no token is created here."""
    grants = _private_json(token_file)
    if not isinstance(grants, list) or not 1 <= len(grants) <= 6:
        raise ValueError("token file must contain a non-empty grant list")
    values = metrics(ledger)
    result = []
    with closing(
        sqlite3.connect(
            (Path(root) / "host.sqlite").absolute().as_uri() + "?mode=rw", uri=True
        )
    ) as db:
        stamp = time.time_ns() // 1000000
        seen = set()
        for grant in grants:
            if not isinstance(grant, dict) or set(grant) != {"metric", "token"}:
                raise ValueError("invalid publication grant")
            metric = grant["metric"]
            if metric not in values or not isinstance(grant["token"], str):
                raise ValueError("unknown metric or invalid token")
            if (
                metric in seen
                or not db.execute(
                    "SELECT 1 FROM observations WHERE workspace='provider-telemetry' AND binding=? AND digest=? AND expires>unixepoch()",
                    (metric, hashlib.sha256(grant["token"].encode()).hexdigest()),
                ).fetchone()
            ):
                raise observations.PublicationError(403)
            seen.add(metric)
        for grant in grants:
            metric = grant["metric"]
            sample = {
                "publisher": "local-provider-ledger",
                "observedAtMs": stamp,
                "quality": "good",
                "value": str(values[metric]),
            }
            result.append(observations.publish(db, grant["token"], sample))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--tokens",
        dest="token_file",
        type=Path,
        required=True,
        help="private host-issued publication-token file",
    )
    print(json.dumps({"published": publish(**vars(parser.parse_args()))}))
