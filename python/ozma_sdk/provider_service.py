# SPDX-License-Identifier: MIT
"""Loopback-only HTTP service for independently managed maintenance ledgers."""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .maintenance_provider import _canonical, _DESCRIPTOR_KEYS, _HEX64

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def _db(path):
    return sqlite3.connect(str(path), timeout=3)


def _private_path(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        import stat

        st = os.fstat(fd)
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or st.st_mode & 0o077
            or st.st_nlink != 1
        ):
            raise PermissionError("private ledger required")
    finally:
        os.close(fd)
    return path


def _initialize(path):
    with closing(_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='provider_owner'"
        ).fetchone():
            raise ValueError("native witness required")
        db.execute(
            "CREATE TABLE IF NOT EXISTS provider_credentials (handle TEXT PRIMARY KEY, digest TEXT NOT NULL, pin TEXT NOT NULL, expires INTEGER NOT NULL, capacity INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS maintenance_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS maintenance_requests (id TEXT PRIMARY KEY, descriptor TEXT NOT NULL, receipt TEXT NOT NULL)"
        )
        db.execute(
            "INSERT OR IGNORE INTO maintenance_metadata VALUES('installation',lower(hex(randomblob(32))))"
        )


def _credentials(path, handle, secret):
    if (
        not isinstance(handle, str)
        or not _HEX64.fullmatch(handle)
        or not isinstance(secret, str)
    ):
        return None
    with closing(_db(path)) as db:
        row = db.execute(
            "SELECT digest,pin,expires,capacity FROM provider_credentials WHERE handle=?",
            (handle,),
        ).fetchone()
    if (
        row is None
        or row[2] <= int(time.time())
        or not hmac.compare_digest(row[0], hashlib.sha256(secret.encode()).hexdigest())
    ):
        return None
    return row[1], row[3]


def issue(path: Path, pin: str, ttl: int, capacity: int):
    if not isinstance(pin, str) or _HEX64.fullmatch(pin) is None:
        raise ValueError("pin must be 64 lowercase hexadecimal characters")
    if type(ttl) is not int or not 1 <= ttl <= 86400:
        raise ValueError("ttl must be an integer in 1..86400")
    if type(capacity) is not int or not 1 <= capacity <= 1024:
        raise ValueError("capacity must be an integer in 1..1024")
    path = _private_path(path)
    _initialize(path)
    handle, secret = secrets.token_hex(32), secrets.token_urlsafe(32)
    with closing(_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "DELETE FROM provider_credentials WHERE expires<=?", (int(time.time()),)
        )
        if db.execute("SELECT count(*) FROM provider_credentials").fetchone()[0] >= 16:
            raise ValueError("credential limit reached")
        db.execute(
            "INSERT OR IGNORE INTO maintenance_metadata VALUES('remote_capacity',?)",
            (str(capacity),),
        )
        if (
            db.execute(
                "SELECT value FROM maintenance_metadata WHERE key='remote_capacity'"
            ).fetchone()[0]
            != str(capacity)
            or db.execute(
                "SELECT 1 FROM maintenance_metadata WHERE key='capacity'"
            ).fetchone()
        ):
            raise ValueError("dedicated remote ledger with fixed capacity required")
        db.execute(
            "INSERT INTO provider_credentials(handle,digest,pin,expires,capacity) VALUES (?,?,?,?,?)",
            (
                handle,
                hashlib.sha256(secret.encode()).hexdigest(),
                pin,
                int(time.time()) + ttl,
                capacity,
            ),
        )
    return handle, secret


def revoke(path: Path, handle: str) -> bool:
    path = _private_path(path)
    _initialize(path)
    with closing(_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            "DELETE FROM provider_credentials WHERE handle=?", (handle,)
        )
        return cursor.rowcount == 1


class Server(HTTPServer):
    """HTTP server restricted to loopback, intended to sit behind an HTTPS proxy."""

    def __init__(self, path: Path, port: int = 0, *, quorum=None):
        self.path = _private_path(path)
        _initialize(self.path)
        self.quorum = quorum
        with closing(_db(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if quorum is not None:
                if (
                    db.execute("SELECT count(*) FROM maintenance_requests").fetchone()[
                        0
                    ]
                    or db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name IN ('provider_handoff','provider_owner')"
                    ).fetchone()
                ):
                    raise ValueError("fresh dedicated quorum ledger required")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS provider_quorum(installation TEXT PRIMARY KEY,owner TEXT)"
                )
                db.execute(
                    "INSERT OR IGNORE INTO maintenance_metadata VALUES('quorum','1')"
                )
                db.execute(
                    "CREATE TRIGGER IF NOT EXISTS quorum_only BEFORE INSERT ON maintenance_requests BEGIN SELECT RAISE(ABORT,'quorum required');END"
                )
                db.execute(
                    "INSERT INTO provider_quorum SELECT ?,? WHERE NOT EXISTS(SELECT 1 FROM provider_quorum)",
                    (quorum.installation, quorum.owner),
                )
                if db.execute("SELECT * FROM provider_quorum").fetchall() != [
                    (quorum.installation, quorum.owner)
                ]:
                    raise ValueError("wrong quorum binding")
            elif db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='provider_quorum'"
            ).fetchone():
                raise ValueError("quorum required")
        super().__init__(("127.0.0.1", port), _Handler)
        self.server_port = self.server_address[1]
        self.origin = f"http://127.0.0.1:{self.server_port}"


class _Handler(BaseHTTPRequestHandler):
    timeout = 5
    server_version = "OzmaProvider/1"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Request paths and headers may contain bearer credentials; never log requests.
        return

    def _respond(self, status, value=None):
        body = b"" if value is None else _canonical(value).encode("utf-8")
        self.send_response(status)
        if value is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_POST(self):
        if self.headers.get("Transfer-Encoding") is not None or any(
            len(self.headers.get_all(k, [])) != 1
            for k in (
                "Content-Length",
                "Authorization",
                "Content-Type",
                "X-Ozma-Action",
            )
        ):
            return self._respond(400)
        length = self.headers.get("Content-Length")
        if (
            length is None
            or len(length) > 4
            or not length.isascii()
            or not length.isdecimal()
            or int(length) > 1024
        ):
            return self._respond(413 if length and length.isdecimal() else 400)
        if (
            self.headers.get("X-Ozma-Action") != "1"
            or self.headers.get_content_type() != "application/json"
        ):
            return self._respond(400)
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return self._respond(401)
        secret = auth[7:]
        if _TOKEN.fullmatch(secret) is None:
            return self._respond(401)
        try:
            body = self.rfile.read(int(length))
            value = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return self._respond(400)
        if self.path == "/provider/capabilities":
            if value != {}:
                return self._respond(400)
            cred = self._credential(secret)
            if cred is None:
                return self._respond(403)
            pin, capacity = cred
            with closing(_db(self.server.path)) as db:
                remaining = max(
                    0,
                    capacity
                    - db.execute(
                        "SELECT COUNT(*) FROM maintenance_requests"
                    ).fetchone()[0],
                )
                installation = db.execute(
                    "SELECT value FROM maintenance_metadata WHERE key='installation'"
                ).fetchone()[0]
            if self.server.quorum:
                try:
                    remaining = self.server.quorum.remaining(pin, capacity)
                    installation = self.server.quorum.installation
                except Exception:
                    return self._respond(503)
            return self._respond(
                200,
                {
                    "installation": installation,
                    "schema": "org.ozma.maintenance-provider/1",
                    "provider": "remote-ledger",
                    "operation": "record-service-request",
                    "evidence": "accepted",
                    "pin": pin,
                    "capacity": capacity,
                    "remaining": remaining,
                },
            )
        if self.path not in (
            "/provider/lookup",
            "/provider/submit",
            "/provider/cancel",
        ) or not isinstance(value, dict):
            return self._respond(404)
        cred = self._credential(secret)
        if cred is None:
            return self._respond(403)
        pin, capacity = cred
        if (
            set(value) != _DESCRIPTOR_KEYS
            or value.get("schema") != "org.ozma.maintenance-operation/1"
            or value.get("operation") != "record-service-request"
            or not isinstance(value.get("id"), str)
            or _HEX64.fullmatch(value["id"]) is None
            or value.get("pin") != pin
            or not isinstance(value.get("pin"), str)
            or _HEX64.fullmatch(value["pin"]) is None
            or type(value.get("job")) is not int
            or value["job"] <= 0
            or value.get("provider") != "remote-ledger"
            or value.get("evidence") != "accepted"
        ):
            return self._respond(403 if value.get("pin") != pin else 400)
        encoded = _canonical(value)
        with closing(_db(self.server.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Revalidate authorization and policy under the write lock.
            row = db.execute(
                "SELECT digest,pin,expires,capacity FROM provider_credentials WHERE digest=?",
                (hashlib.sha256(secret.encode()).hexdigest(),),
            ).fetchone()
            if row is None or row[2] <= int(time.time()) or row[1] != pin:
                return self._respond(403)
            if self.server.quorum:
                try:
                    status, result = self.server.quorum.decide(
                        value, self.path.rsplit("/", 1)[1], capacity
                    )
                except Exception:
                    return self._respond(503)
                return self._respond(status, result)
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name IN ('provider_owner','provider_quorum')"
            ).fetchone():
                return self._respond(503)
            existing = db.execute(
                "SELECT descriptor,receipt FROM maintenance_requests WHERE id=?",
                (value["id"],),
            ).fetchone()
            if existing:
                if existing[0] != encoded:
                    return self._respond(409)
                return self._respond(200, json.loads(existing[1]))
            if self.path.endswith("/lookup"):
                return self._respond(204)
            if (
                db.execute("SELECT COUNT(*) FROM maintenance_requests").fetchone()[0]
                >= row[3]
            ):
                return self._respond(507)
            receipt = {
                "schema": "org.ozma.maintenance-receipt/1",
                "id": value["id"],
                "provider": "remote-ledger",
                "status": "accepted",
                "reference": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                "acceptedAtMs": time.time_ns() // 1_000_000,
            }
            if self.path.endswith("/cancel"):
                receipt["status"] = "cancelled"
                receipt["schema"] = "org.ozma.maintenance-cancellation/1"
                receipt["cancelledAtMs"] = receipt.pop("acceptedAtMs")
            db.execute(
                "INSERT INTO maintenance_requests(id,descriptor,receipt) VALUES (?,?,?)",
                (value["id"], encoded, _canonical(receipt)),
            )
        return self._respond(200, receipt)

    def _credential(self, secret):
        with closing(_db(self.server.path)) as db:
            row = db.execute(
                "SELECT handle FROM provider_credentials WHERE digest=?",
                (hashlib.sha256(secret.encode()).hexdigest(),),
            ).fetchone()
        if row is None:
            return None
        return _credentials(self.server.path, row[0], secret)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("issue")
    p.add_argument("path", type=Path)
    p.add_argument("pin")
    p.add_argument("--ttl", type=int, required=True)
    p.add_argument("--capacity", type=int, required=True)
    p = sub.add_parser("revoke")
    p.add_argument("path", type=Path)
    p.add_argument("handle")
    p = sub.add_parser("serve")
    p.add_argument("path", type=Path)
    p.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    if args.command == "issue":
        handle, secret = issue(args.path, args.pin, args.ttl, args.capacity)
        print(json.dumps({"handle": handle, "secret": secret}))
    elif args.command == "revoke":
        print(json.dumps({"revoked": revoke(args.path, args.handle)}))
    else:
        server = Server(args.path, args.port)
        try:
            server.serve_forever()
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
