# SPDX-License-Identifier: MIT
"""Experimental loopback delivery host. The operator owns packages and grants."""

import argparse
import base64
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from .ozmapack import Package
from .ozmads_quantity import timed, checked_observation
from . import observations
from .ozmapack_ro import Image, export
from . import ozmapack_widget
from . import delivery_records
from .delta_ledger import Ledger
from .ozmaqueue import OzmaQueue
from .delivery_ozagia import invoke as ozagia_invoke
from . import delivery_boards, delivery_projections, delivery_live
from . import delivery_intent

KINDS = (
    "calculator",
    "notes",
    "markdown",
    "contacts",
    "calendar",
    "files",
    "gallery",
    "dashboard",
    "monitor",
    "report",
    "records",
    "writer",
    "sheets",
    "slides",
    "canvas",
    "draw",
    "ozagia",
    "admin",
    "document",
    "workspace",
)
SCHEMA = "org.ozma.delivery/1"
MAX = 65536
ASSETS = Path(__file__).with_name("delivery_assets")
DDL = """
CREATE TABLE apps(id TEXT PRIMARY KEY, title TEXT, kind TEXT, pin TEXT, resource TEXT);
CREATE TABLE users(name TEXT PRIMARY KEY, digest TEXT, home TEXT);
CREATE TABLE grants(name TEXT, app TEXT, capability TEXT, PRIMARY KEY(name,app));
CREATE TABLE state(name TEXT, app TEXT, version INTEGER, value TEXT, PRIMARY KEY(name,app));
CREATE TABLE events(id INTEGER PRIMARY KEY, stamp INTEGER, name TEXT, app TEXT, operation TEXT, outcome INTEGER, pin TEXT);
CREATE INDEX user_events ON events(name,id);
"""


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def connect(root):
    db = sqlite3.connect(root / "host.sqlite", timeout=3, isolation_level=None)
    db.execute("PRAGMA cache_size=-512")
    return db


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        "[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value
    ):
        raise ValueError("invalid identifier")
    return value


def validate(app):
    identifier(app["id"])
    if (
        app.get("kind") == "workspace"
        and app.get("composition", {}).get("schema") != delivery_intent.COMPOSITION
    ):
        raise ValueError("missing composition")
    if (
        app.get("kind") in ("document", "workspace")
        or "application" in app
        or "intent" in app
    ):
        delivery_intent.verify(app)
    if app["kind"] == "records":
        delivery_records.schema(app)
    if (
        app["kind"] not in KINDS
        or not isinstance(app["title"], str)
        or not 1 <= len(app["title"]) <= 128
        or len(encode(app)) > MAX
    ):
        raise ValueError("invalid app")
    for f in app.get("files", []):
        if not all(identifier(part) for part in f["path"].split("/")):
            raise ValueError("invalid resource")


def workspace_children(pack, app):
    parts = []
    children = []
    members = app["composition"].get("members")
    if not isinstance(members, list) or not 2 <= len(members) <= 12:
        raise ValueError("invalid workspace size")
    for member in members:
        key = "surface:" + app["id"] + ":" + identifier(member["id"])
        resource = pack.resolve(key)
        if resource.kind != SCHEMA or resource.size > MAX:
            raise ValueError("invalid surface manifest")
        child = json.loads(resource.read(0, resource.size))
        validate(child)
        parts.append(
            dict(
                id=member["id"],
                title=child["title"],
                role=child["surface"],
                save=child["intent"]["extensions"][delivery_intent.SAVE_INTENT],
            )
        )
        children.append((key, child))
    expected = delivery_intent.compose_workspace(
        dict(
            schema=delivery_intent.COMPOSITION,
            id=app["id"],
            title=app["title"],
            surfaces=parts,
            **{
                k: app["composition"][k]
                for k in ("countPolicy", "notifyOnSave", "watchReadings")
                if k in app["composition"]
            },
            **(
                {"countProviders": app["composition"]["countProviders"]}
                if "countProviders" in app["composition"]
                else {}
            ),
            **(
                {"dataContract": app["composition"]["dataContract"]}
                if "dataContract" in app["composition"]
                else {}
            ),
            **(
                {"refreshMs": app["composition"]["refreshMs"]}
                if "refreshMs" in app["composition"]
                else {}
            ),
            **(
                {"bindings": app["composition"]["bindings"]}
                if "bindings" in app["composition"]
                else {}
            ),
        )
    )
    if expected != (app, [child for _, child in children]):
        raise ValueError("workspace binding mismatch")
    return children


def configure_summaries(db, app, pin):
    composition = app["composition"]
    providers = composition.get("countPolicy", {}).get(
        "providers", composition.get("countProviders", [])
    )
    if not providers:
        return
    if "worker" in providers:
        db.execute("""CREATE TABLE IF NOT EXISTS count_worker(
            name TEXT, app TEXT, measure TEXT, pin TEXT, revision TEXT, version INTEGER, point TEXT, total INTEGER,
            PRIMARY KEY(name,app,measure))""")
    if "summary" not in providers:
        return
    db.execute("""CREATE TABLE IF NOT EXISTS count_sources(
        app TEXT, pin TEXT, measure TEXT, revision TEXT, PRIMARY KEY(app,pin,measure))""")
    db.execute("""CREATE TABLE IF NOT EXISTS count_summary(
        name TEXT, app TEXT, measure TEXT, pin TEXT, revision TEXT, version INTEGER, point TEXT, total INTEGER,
        PRIMARY KEY(name,app,measure))""")
    sources = {m["id"]: m["target"] for m in composition["members"]}
    db.executemany(
        "INSERT OR IGNORE INTO count_sources VALUES(?,?,?,?)",
        [
            (sources[b["source"]], pin, b["measure"], composition["dataRevision"])
            for b in composition["bindings"]
            if b["type"] == "integer"
        ],
    )


def resolve_count(db, user, target, pin, binding, policy):
    """Discover only approved local providers, in declared order, inside the plan transaction."""
    for provider in policy["providers"]:
        if provider == "collection":
            size = db.execute(
                "SELECT length(CAST(value AS BLOB)) FROM state WHERE name=? AND app=?",
                (user, target),
            ).fetchone()
            if not size or size[0] <= policy["maxCollectionBytes"]:
                return None
            continue
        table = {"worker": "count_worker", "summary": "count_summary"}[provider]
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone():
            continue
        row = db.execute(
            f"""SELECT c.version,c.total FROM {table} c
            JOIN state s ON s.name=c.name AND s.app=c.app AND s.version=c.version
            WHERE c.name=? AND c.app=? AND c.measure=? AND c.pin=? AND c.revision=?
            AND c.point=(SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1)""",
            (
                user,
                target,
                binding["measure"],
                pin,
                delivery_intent.DATA_REVISION,
                encode([user, target]).decode(),
            ),
        ).fetchone()
        if row:
            return provider, *row
    version = db.execute(
        "SELECT version FROM state WHERE name=? AND app=?", (user, target)
    ).fetchone()
    return 'unavailable',version[0] if version else 0,None


def stage_provider(root, image, pin, workspace):
    """Verify an operator-selected provider image without installing apps or grants."""
    if not re.fullmatch("[0-9a-f]{64}", pin):
        raise ValueError("invalid provider pin")
    key = "app:" + identifier(workspace)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / "provider"
        shutil.copyfile(image, staged)
        with Image(staged, pin=pin) as pack:
            pack.verify()
            manifest = pack.resolve(key)
            if manifest.kind != SCHEMA or manifest.size > MAX:
                raise ValueError("invalid provider manifest")
            app = json.loads(manifest.read(0, manifest.size))
            validate(app)
            if (
                app["id"] != workspace
                or app["kind"] != "workspace"
                or app["composition"].get("dataRevision")
                != delivery_intent.DATA_REVISION
            ):
                raise ValueError("invalid provider workspace")
            workspace_children(pack, app)
        dest = Path(root) / (pin + ".ozro")
        try:
            os.link(staged, dest)
        except FileExistsError:
            with Image(dest, pin=pin) as existing:
                existing.verify()


def admit(root, image, pin, ids, users, *, capabilities=()):
    """Operator-side admission; image placement never comes from an HTTP request."""
    root = Path(root)
    with tempfile.TemporaryDirectory(dir=root) as tmp, closing(connect(root)) as db:
        staged = Path(tmp) / "new"
        shutil.copyfile(image, staged)
        with Image(staged, pin=pin) as pack:
            pack.verify()
            db.execute("BEGIN IMMEDIATE")
            for u in users:
                if not db.execute("SELECT 1 FROM users WHERE name=?", (u,)).fetchone():
                    raise ValueError("unknown principal")
            for name in ids:
                key = "app:" + identifier(name)
                r = pack.resolve(key)
                if r.kind != SCHEMA or r.size > MAX:
                    raise ValueError("invalid manifest")
                app = json.loads(r.read(0, r.size))
                validate(app)
                if app["id"] != name:
                    raise ValueError("wrong app")
                for f in app.get("files", []):
                    item = pack.resolve("file:" + name + ":" + f["path"])
                    if item.size != f["size"]:
                        raise ValueError("wrong size")
                db.execute(
                    "INSERT INTO apps VALUES(?,?,?,?,?)",
                    (name, app["title"], app["kind"], pin, key),
                )
                capability = app["kind"] if app["kind"] in capabilities else None
                db.executemany(
                    "INSERT INTO grants VALUES(?,?,?)",
                    [(u, name, capability) for u in users],
                )
                if app["kind"] == "workspace":
                    if (
                        "workspace" not in capabilities
                        or "document" not in capabilities
                        or "guest" in users
                    ):
                        raise ValueError("workspace and document permissions required")
                    for event in ("DELETE", "UPDATE"):
                        db.execute(f"""CREATE TRIGGER IF NOT EXISTS revoke_workspace_children_{event}
                            AFTER {event} ON grants WHEN OLD.capability='workspace'
                            BEGIN DELETE FROM grants WHERE name=OLD.name AND app IN
                            (SELECT id FROM apps WHERE instr(resource,'surface:'||OLD.app||':')=1); END""")
                    db.execute("""CREATE TRIGGER IF NOT EXISTS revoke_workspace_parent_delete
                        AFTER DELETE ON apps WHEN OLD.kind='workspace'
                        BEGIN DELETE FROM grants WHERE app IN
                        (SELECT id FROM apps WHERE instr(resource,'surface:'||OLD.id||':')=1); END""")
                    db.execute("""CREATE TRIGGER IF NOT EXISTS revoke_workspace_parent_update
                        AFTER UPDATE OF id,pin,kind,resource ON apps WHEN OLD.kind='workspace'
                        BEGIN DELETE FROM grants WHERE app IN
                        (SELECT id FROM apps WHERE instr(resource,'surface:'||OLD.id||':')=1); END""")
                    for resource, child in workspace_children(pack, app):
                        db.execute(
                            "INSERT INTO apps VALUES(?,?,?,?,?)",
                            (child["id"], child["title"], "document", pin, resource),
                        )
                        db.executemany(
                            "INSERT INTO grants VALUES(?,?,'document')",
                            [(u, child["id"]) for u in users],
                        )
                    configure_summaries(db,app,pin)
                    from .incidents import configure
                    configure(db,app,pin)
            dest = root / (pin + ".ozro")
            if not dest.exists():
                os.link(staged, dest)
            db.commit()


def bundle(path, apps, files=()):
    with (
        tempfile.TemporaryDirectory() as tmp,
        Package.create(Path(tmp) / "suite") as pack,
    ):
        with pack.workspace(expected=pack.head) as w:
            seen = set()
            for app in apps:
                if app["id"] in seen:
                    raise ValueError("duplicate application")
                seen.add(app["id"])
                if app.get("schema") == delivery_intent.COMPOSITION:
                    app, children = delivery_intent.compose_workspace(app)
                    for member, child in zip(app["composition"]["members"], children):
                        validate(child)
                        w.put(
                            "surface:" + app["id"] + ":" + member["id"],
                            encode(child),
                            kind=SCHEMA,
                        )
                elif app.get("kind") == "workspace":
                    raise ValueError("use workspace source")
                if app.get("schema") == delivery_intent.DOCUMENT_PROFILE:
                    app = delivery_intent.compose(app)
                validate(app)
                if app['kind'] in delivery_intent.ROLES:
                    policy=app.get('intent',{}).get('extensions',{}).get(delivery_intent.SAVE_INTENT,delivery_intent.DEFAULT_SAVE)
                    app = {**app, **delivery_intent.records(app,save_intent=policy)}
                    validate(app)
                w.put("app:" + app["id"], encode(app), kind=SCHEMA)
            for name, rel, data in files:
                w.put("file:" + name + ":" + rel, data)
        return export(pack, path, expected=pack.head)


def init(root, count):
    if not 1 <= count <= 1000:
        raise ValueError("count must be 1..1000")
    root.mkdir(mode=0o700)
    fixture = KINDS[: KINDS.index("records")]
    ids = [fixture[i] if i < len(fixture) else f"catalog-{i}" for i in range(count)]
    credentials = {}
    with closing(connect(root)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(DDL)
        for u, home in [("guest", 0), ("alice", 7), ("bob", 2), ("other.alice", 0)]:
            password = secrets.token_urlsafe(32)
            if u != "guest":
                credentials[u] = password
            db.execute(
                "INSERT INTO users VALUES(?,?,?)",
                (u, hashlib.sha256(password.encode()).hexdigest(), ids[home % count]),
            )
    (root / "accounts.json").write_bytes(encode(credentials))
    (root / "accounts.json").chmod(0o600)
    with tempfile.TemporaryDirectory() as tmp:
        widgets = Path(tmp) / "widgets.ozma"
        source = {
            "schema": "org.ozma.authoring-package/1",
            "id": "org.ozma.delivery.widgets",
            "version": "1.0",
            "kind": "widget-set",
            "widgets": {},
        }
        for label in ["Applications", "Providers"]:
            source["widgets"][label] = {
                "id": label,
                "label": label,
                "kind": "number",
                "source": {"format": "ozma.widget-ir", "source_hash": "0" * 64},
            }
        receipt = ozmapack_widget.create(widgets, encode(source))
        with Package.open(widgets) as pack:
            cards = []
            for k, value in [("Applications", count), ("Providers", 3)]:
                r = pack.resolve("widget:" + k)
                doc = json.loads(r.open().read())
                cards.append(
                    {
                        "label": doc["label"],
                        "value": value,
                        "revision": r.revision,
                        "source": receipt["head"],
                    }
                )
        shutil.copyfile(widgets, root / "widgets.ozma")
        apps = []
        files = []
        for i, name in enumerate(ids):
            kind = fixture[i % len(fixture)]
            app = {
                "id": name,
                "kind": kind,
                "title": name.title(),
                "widgets": cards if kind == "dashboard" else [],
                "files": [],
            }
            if kind in ("files", "gallery"):
                if kind == "files":
                    rel = "projects/ozma/guide/readme.txt"
                    data = b"OzmaPack resource aperture\n" * 100
                else:
                    import struct, zlib

                    def chunk(tag, body):
                        return (
                            struct.pack(">I", len(body))
                            + tag
                            + body
                            + struct.pack(">I", zlib.crc32(tag + body))
                        )

                    rel = "photos/gradient.png"
                    data = (
                        b"\x89PNG\r\n\x1a\n"
                        + chunk(
                            b"IHDR", struct.pack(">IIBBBBB", 128, 96, 8, 2, 0, 0, 0)
                        )
                        + chunk(
                            b"IDAT",
                            zlib.compress(
                                b"".join(
                                    b"\0"
                                    + b"".join(
                                        bytes([x * 2, y * 2, 160]) for x in range(128)
                                    )
                                    for y in range(96)
                                )
                            ),
                        )
                        + chunk(b"IEND", b"")
                    )
                files.append((name, rel, data))
                app["files"].append({"path": rel, "size": len(data)})
            apps.append(app)
        path = Path(tmp) / "suite"
        info = bundle(path, apps, files)
        admit(root, path, info["pin"], ids, ["alice", "bob"], capabilities=KINDS)
    with closing(connect(root)) as db:
        db.execute("INSERT INTO grants VALUES('guest','calculator',NULL)")
        db.execute("INSERT INTO grants VALUES('other.alice','calculator',NULL)")
        if count >= 2:
            db.execute("INSERT INTO grants VALUES('other.alice','notes','notes')")
        db.execute(
            "DELETE FROM grants WHERE name='bob' AND app IN (SELECT id FROM apps WHERE kind='monitor')"
        )
    return info


class Denied(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _record(self, status, deadline=None):
        def budget():
            if deadline is not None:
                remaining = math.ceil((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    raise sqlite3.OperationalError("audit writer timeout")
                self.db.execute(f"PRAGMA busy_timeout={remaining}")

        budget()
        event = self.db.execute(
            "INSERT INTO events(stamp,name,app,operation,outcome,pin) VALUES(?,?,?,?,?,?)",
            (int(time.time()), self.user, self.app, self.op, status, self.pin),
        ).lastrowid
        if event % 1024 == 0:
            budget()
            self.db.execute("DELETE FROM events WHERE id<=?", (event - 10000,))

    def _audit(self, status):
        # Never queue a transaction that may already own SQLite's writer lock.
        if self.db.in_transaction:
            return self._record(status)
        # Only one local audit writer should back off in SQLite. Charge time
        # spent waiting for that writer against the same busy timeout.
        timeout = self.db.execute("PRAGMA busy_timeout").fetchone()[0]
        if not timeout:
            return self._record(status)
        deadline = time.monotonic() + timeout / 1000
        if not self.server.audit_lock.acquire(timeout=timeout / 1000):
            raise sqlite3.OperationalError("audit writer timeout")
        try:
            self._record(status, deadline)
        finally:
            self.server.audit_lock.release()
            self.db.execute(f"PRAGMA busy_timeout={timeout}")

    def reply(self, status, body, mime="application/json", public=False, **headers):
        if not isinstance(body, bytes):
            body = encode(body)
        self._audit(status)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control",
            "public, max-age=31536000, immutable" if public else "private, no-store",
        )
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def identity(self):
        auth = self.headers.get("Authorization")
        if auth is None:
            return "guest"
        if auth.startswith("Bearer "):
            if len(self.headers.get_all("Authorization")) != 1:
                raise Denied(401)
            url = urlsplit(self.path)
            query = parse_qs(url.query, keep_blank_values=True)
            if (
                self.command != "GET"
                or url.path != "/plan"
                or query.get("view") not in (["offers"], ["readings"])
                or any(
                    len(query.get(k, [])) != 1 or not query[k][0]
                    for k in ("app", "surface", "binding")
                )
            ):
                raise Denied(403)
            self.db.execute("BEGIN")
            if not self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reading_tokens'"
            ).fetchone():
                raise Denied(401)
            row = self.db.execute(
                """SELECT t.name FROM reading_tokens t JOIN users u ON u.name=t.name
                JOIN apps a ON t.workspace=a.id AND t.pin=a.pin AND a.kind='workspace'
                WHERE t.digest=? AND t.workspace=? AND t.surface=? AND t.binding=? AND t.expires>unixepoch()""",
                (
                    hashlib.sha256(auth[7:].encode()).hexdigest(),
                    query["app"][0],
                    query["surface"][0],
                    query["binding"][0],
                ),
            ).fetchone()
            if not row:
                raise Denied(403)
            return row[0]
        try:
            scheme, text = auth.split(" ", 1)
            user, password = (
                base64.b64decode(text, validate=True).decode().split(":", 1)
            )
        except ValueError:
            raise Denied(401) from None
        row = self.db.execute(
            "SELECT digest FROM users WHERE name=?", (user,)
        ).fetchone()
        if (
            scheme.lower() != "basic"
            or user == "guest"
            or not row
            or not secrets.compare_digest(
                row[0], hashlib.sha256(password.encode()).hexdigest()
            )
        ):
            raise Denied(401)
        return user

    def handle_request(self):
        self.remote_result = None
        self.user = "unknown"
        self.app = ""
        self.pin = ""
        self.op = "request"
        with closing(connect(self.server.root)) as self.db:
            try:
                self.dispatch()
            except (Denied, observations.PublicationError) as e:
                self.db.rollback()
                code = e.args[0]
                headers = (
                    {"WWW-Authenticate": 'Basic realm="Ozma"'} if code == 401 else {}
                )
                self.reply(code, {"error": code}, **headers)
            except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
                self.db.rollback()
                self.reply(400, {"error": "invalid input"})

    do_GET = do_POST = do_PUT = handle_request

    def dispatch(self):
        host = self.headers.get("Host")
        get = self.command == "GET"
        if host not in (
            "127.0.0.1:" + str(self.server.server_port),
            "localhost:" + str(self.server.server_port),
        ):
            raise Denied(403)
        if not get and (
            self.headers.get("X-Ozma-Action") != "1"
            or self.headers.get_content_type() != "application/json"
            or self.headers.get("Origin", self.server.scheme + host)
            != self.server.scheme + host
        ):
            raise Denied(403)
        url = urlsplit(self.path)
        path = unquote(url.path, errors="strict")
        if get and path == "/sw.js":
            return self.reply(200, self.server.worker, "text/javascript")
        if get and path == "/offline.html":
            return self.reply(200, self.server.shell, "text/html; charset=utf-8")
        if get and path in self.server.assets:
            body, mime = self.server.assets[path]
            return self.reply(200, body, mime, True)
        if self.command == "POST" and self.path in (
            "/observations",
            "/maintenance/claim",
            "/maintenance/finish",
        ):
            if (
                self.headers.get("Transfer-Encoding")
                or len(self.headers.get_all("Content-Length", [])) != 1
            ):
                raise Denied(400)
            auth = self.headers.get("Authorization", "")
            if len(
                self.headers.get_all("Authorization", [])
            ) != 1 or not auth.startswith("Bearer "):
                raise Denied(403)
            length = int(self.headers.get("Content-Length", "-1"))
            if not 1 <= length <= 1024:
                raise Denied(413)
            if self.path.startswith("/maintenance/"):
                from .maintenance import delegated

                command = self.path.rsplit("/", 1)[1]
                self.op = "maintenance." + command
                self.user, self.app, self.pin, result = delegated(
                    self.server.root,
                    auth[7:],
                    command,
                    json.loads(self.rfile.read(length)),
                )
                return (
                    self.reply(204, b"", "application/octet-stream")
                    if result is None
                    else self.reply(200, result)
                )
            self.op = "publish"
            self.user, self.app, self.pin, version = observations.publish(
                self.db, auth[7:], json.loads(self.rfile.read(length))
            )
            return self.reply(200, dict(version=version))
        self.user = self.identity()
        if self.command == 'POST' and self.path == '/settings':
            from .program_settings import LayoutSettings
            from .program_sync import LayoutSettingsService

            if self.user == 'guest' or len(self.headers.get_all('Authorization', [])) != 1:
                raise Denied(403)
            if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) != 1:
                raise Denied(400)
            size = int(self.headers['Content-Length'])
            if not 1 <= size <= 1024:
                raise Denied(413)
            self.op = 'layout.settings'
            settings = LayoutSettings(self.db, lambda _: self.user, lambda actor, action: actor == self.user)
            try:
                result = LayoutSettingsService(settings).handle(None, json.loads(self.rfile.read(size)))
            except ValueError as error:
                if str(error) == 'stale settings version':
                    raise Denied(409) from error
                raise
            return self.reply(200, result)
        if self.command == "POST" and self.path in ("/incidents/ack",'/maintenance/control'):
            from .incidents import acknowledge

            if (
                self.user == "guest"
                or len(self.headers.get_all("Authorization", [])) != 1
            ):
                raise Denied(403)
            if (
                self.headers.get("Transfer-Encoding")
                or len(self.headers.get_all("Content-Length", [])) != 1
            ):
                raise Denied(400)
            length = int(self.headers["Content-Length"])
            if not 1 <= length <= 1024:
                raise Denied(413)
            if self.path=='/maintenance/control':
                from .maintenance_dispatch import control
                self.op='maintenance.control'
                return self.reply(200,control(self.db,self.user,json.loads(self.rfile.read(length))))
            self.op = "incident.ack"
            return self.reply(
                200,
                acknowledge(self.db, self.user, json.loads(self.rfile.read(length))),
            )
        if path == "/login" and self.user == "guest":
            raise Denied(401)
        if (
            get
            and path in ("/", "/login")
            and "application/json" not in self.headers.get("Accept", "")
        ):
            return self.reply(200, self.server.shell, "text/html; charset=utf-8")
        op, _, tail = path[1:].partition("/")
        name, _, rel = tail.partition("/")
        if get and path in ("/", "/plan", "/login"):
            op = "plan"
            name = (
                parse_qs(url.query).get("app", [None])[0]
                or self.db.execute(
                    "SELECT home FROM users WHERE name=?", (self.user,)
                ).fetchone()[0]
            )
        if op not in ("plan", "state", "invoke", "resource", "changes"):
            raise Denied(404)
        self.op = op
        self.app = identifier(name)
        if op == "plan" and not self.db.in_transaction:
            # Freeze grants and source versions together for projected values.
            self.db.execute('BEGIN')
        row = self.db.execute(
            "SELECT kind,pin,resource,capability FROM apps JOIN grants ON id=app WHERE name=? AND id=?",
            (self.user, name),
        ).fetchone()
        if not row:
            raise Denied(403)
        kind, self.pin, key, capability = row
        if get and op in ("plan", "resource"):
            with Image(self.server.root / (self.pin + ".ozro"), pin=self.pin) as image:
                r = image.resolve(key)
                app = json.loads(r.read(0, r.size))
                if op == "plan":
                    offset = int(parse_qs(url.query).get("offset", ["0"])[0])
                    if not 0 <= offset < 2**63:
                        raise Denied(400)
                    apps = [
                        {"id": i, "title": t}
                        for i, t in self.db.execute(
                            "SELECT id,title FROM grants JOIN apps ON id=app WHERE name=? AND resource NOT LIKE 'surface:%' ORDER BY app LIMIT 101 OFFSET ?",
                            (self.user, offset),
                        )
                    ]
                    workspace = {}
                    if kind == "workspace":
                        if capability != "workspace" or self.user == "guest":
                            raise Denied(403)
                        allowed = []
                        for m in app["composition"]["members"]:
                            resource = "surface:" + name + ":" + m["id"]
                            row = self.db.execute(
                                "SELECT title FROM apps JOIN grants ON app=id WHERE name=? AND id=? AND resource=? AND pin=? AND kind='document' AND capability='document'",
                                (self.user, m["target"], resource, self.pin),
                            ).fetchone()
                            if row:
                                allowed.append(
                                    dict(id=m["id"], title=row[0], resource=resource)
                                )
                        choices = parse_qs(url.query, keep_blank_values=True).get(
                            "surface", [None]
                        )
                        if len(choices) != 1:
                            raise Denied(400)
                        chosen = choices[0]
                        selected = next(
                            (s for s in allowed if chosen is None or s["id"] == chosen),
                            None,
                        )
                        if not selected:
                            raise Denied(403)
                        workspace = {
                            "workspace": dict(
                                id=name,
                                title=app["title"],
                                revision=r.revision,
                                application=app["application"],
                                intent=app["intent"],
                                selected=selected["id"],
                                surfaces=[
                                    dict(id=s["id"], title=s["title"]) for s in allowed
                                ],
                            )
                        }
                        composition = app["composition"]
                        if "dataContract" in composition and (
                            composition["dataContract"]
                            != delivery_intent.DATA_CONTRACT["schema"]
                            or composition.get("dataRevision")
                            != delivery_intent.DATA_REVISION
                        ):
                            raise Denied(409)
                        bindings = composition.get("bindings", [])
                        sources = {
                            m["id"]: m["target"] for m in app["composition"]["members"]
                        }
                        visible = {s["id"] for s in allowed}
                        query = parse_qs(url.query, keep_blank_values=True)
                        route_key = (self.user, name, selected["id"])
                        routes = self.server.reading_routes
                        group = routes.routes.get(route_key, {})
                        # A delegated client cannot forward another owner's data.
                        if group and self.headers.get("Authorization", "").startswith(
                            "Bearer "
                        ):
                            if query.get("binding", [None])[0] in group:
                                raise Denied(403)
                        if any(
                            len(query.get(k, [])) > 1
                            for k in ("binding", "view", "since")
                        ):
                            raise Denied(400)
                        if "binding" in query and query.get("view") not in (
                            ["readings"],
                            ["offers"],
                        ):
                            raise Denied(400)
                        if query.get("view") == ["offers"]:
                            offers = [
                                dict(
                                    id=b["id"],
                                    source=b["source"],
                                    type=b["type"],
                                    measure=b.get("measure"),
                                )
                                for b in bindings
                                if selected["id"] in b["targets"]
                                and b["source"] in visible
                                and (
                                    "binding" not in query
                                    or query["binding"] == [b["id"]]
                                )
                            ]
                            if "binding" in query and not offers:
                                raise Denied(403)
                            child = image.resolve(selected["resource"])
                            self.db.commit()
                            return self.reply(
                                200,
                                dict(
                                    schema="org.ozma.workspace-offers/1",
                                    principal=self.user,
                                    pin=self.pin,
                                    workspace=name,
                                    surface=selected["id"],
                                    revision=child.revision,
                                    app=sources[selected["id"]],
                                    access="read",
                                    storage="transient",
                                    watch=False,
                                    offers=offers,
                                ),
                            )
                        requested = query.get("binding", [None])[0]
                        if requested is not None and query.get("view") == ["readings"]:
                            identifier(requested)
                            bindings = [
                                b
                                for b in bindings
                                if b["id"] == requested
                                and selected["id"] in b["targets"]
                                and b["source"] in visible
                            ]
                            if not bindings:
                                raise Denied(403)
                        cursor = None
                        routed = [
                            b["id"]
                            for b in bindings
                            if b["id"] in group
                            and selected["id"] in b["targets"]
                            and b["source"] in visible
                        ]
                        results = {}
                        if routed:
                            if self.remote_result is None:
                                # Release the local snapshot before network I/O. Repeat
                                # identity and grant resolution after the remote read.
                                self.db.commit()
                                self.remote_result = (
                                    route_key,
                                    self.pin,
                                    routes.fetch(route_key, self.pin, routed),
                                )
                                return self.dispatch()
                            if self.remote_result[:2] != (route_key, self.pin):
                                raise Denied(409)
                            results = self.remote_result[2]
                        if query.get("view") == ["readings"] and "since" in query:
                            # The same read transaction covers grants, ledger heads and values.
                            heads = {}
                            for binding in bindings:
                                src = binding["source"]
                                if (
                                    selected["id"] not in binding["targets"]
                                    or src not in visible
                                    or src in heads
                                ):
                                    continue
                                scope = encode([self.user, sources[src]]).decode()
                                head = self.db.execute(
                                    "SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1",
                                    (scope,),
                                ).fetchone()
                                heads[src] = head[0] if head else None
                            identity = [
                                self.user,
                                self.pin,
                                selected["resource"],
                                list(heads.items()),
                            ]
                            if "worker" in composition.get("countPolicy", {}).get(
                                "providers", []
                            ):
                                published = []
                                if self.db.execute(
                                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='count_worker'"
                                ).fetchone():
                                    for src in heads:
                                        published.extend(
                                            self.db.execute(
                                                "SELECT app,measure,point FROM count_worker WHERE name=? AND app=? AND pin=? AND revision=? ORDER BY measure",
                                                (
                                                    self.user,
                                                    sources[src],
                                                    self.pin,
                                                    delivery_intent.DATA_REVISION,
                                                ),
                                            )
                                        )
                                identity.append(published)
                            if requested is not None:
                                identity.append(requested)
                            for remote_id in routed:
                                remote = results.get(remote_id)
                                identity.append(
                                    ["remote", remote_id, remote[1] if remote else None]
                                )
                            cursor = hashlib.sha256(encode(identity)).hexdigest()
                            conditional = all(results.get(k) for k in routed)
                            has_samples = any(
                                timed(b.get("measure"))
                                and b["source"] in visible
                                and selected["id"] in b["targets"]
                                for b in bindings
                            )
                            if (
                                not has_samples
                                and query["since"] == [cursor]
                                and conditional
                            ):
                                self.db.commit()
                                return self.reply(204, b"", "application/octet-stream")
                        if any(
                            b["source"] == selected["id"]
                            and b.get("document") == "primary"
                            for b in bindings
                        ):
                            workspace["workspace"]["documentSlot"] = "primary"
                        snapshots = {}
                        readings = []
                        policy = composition.get("countPolicy")
                        if "countProviders" in composition:
                            policy = dict(
                                providers=composition["countProviders"],
                                maxCollectionBytes=1048576,
                            )
                        for binding in bindings:
                            src = binding["source"]
                            if (
                                selected["id"] not in binding["targets"]
                                or src not in visible
                            ):
                                continue
                            if binding["id"] in group:
                                remote_id = binding["id"]
                                remote = results.get(remote_id)
                                readings.append(
                                    dict(
                                        id=remote_id,
                                        label=binding["label"],
                                        source=src,
                                        type=binding["type"],
                                        measure=binding.get("measure"),
                                        provider="remote",
                                        value=remote[0]["value"] if remote else None,
                                        version=remote[0]["version"] if remote else 0,
                                    )
                                )
                                if remote and timed(binding.get("measure")):
                                    sample = checked_observation(
                                        binding["measure"], remote[0]
                                    )
                                    if sample:
                                        readings[-1].update(sample)
                                    else:
                                        readings[-1]["value"] = None
                                continue
                            if (
                                binding["type"] == "quantity"
                                and binding["measure"]["provenance"] == "publisher"
                            ):
                                if binding.get("input") in group:
                                    # A remote input needs its own separately authorized remote statistic.
                                    readings.append(
                                        dict(
                                            id=binding["id"],
                                            label=binding["label"],
                                            source=src,
                                            type="quantity",
                                            measure=binding["measure"],
                                            provider="unavailable",
                                            value=None,
                                            version=0,
                                        )
                                    )
                                else:
                                    readings.append(
                                        observations.read(
                                            self.db, self.user, name, self.pin, binding
                                        )
                                    )
                                    if "incident" in binding and not self.headers.get(
                                        "Authorization", ""
                                    ).startswith("Bearer "):
                                        from .incidents import latest

                                        incident = latest(
                                            self.db,
                                            (self.user, name, self.pin, binding["id"]),
                                        )
                                        if incident:
                                            readings[-1]["incident"] = incident
                                continue
                            count = policy and binding["type"] == "integer"
                            if count:
                                row = resolve_count(
                                    self.db,
                                    self.user,
                                    sources[src],
                                    self.pin,
                                    binding,
                                    policy,
                                )
                                if row:
                                    readings.append(
                                        dict(
                                            id=binding["id"],
                                            label=binding["label"],
                                            source=src,
                                            version=row[1],
                                            value=row[2],
                                            type="integer",
                                            measure=binding["measure"],
                                            provider=row[0],
                                        )
                                    )
                                    continue
                            if src not in snapshots:
                                version, raw = self.db.execute(
                                    "SELECT version,value FROM state WHERE name=? AND app=?",
                                    (self.user, sources[src]),
                                ).fetchone() or (0, "")
                                snapshots[src] = (
                                    version,
                                    json.loads(raw) if raw else None,
                                )
                            version, collection = snapshots[src]
                            readings.append(
                                dict(
                                    id=binding["id"],
                                    label=binding["label"],
                                    source=src,
                                    **({"provider": "collection"} if count else {}),
                                    version=version,
                                    value=delivery_intent.workspace_snapshot(
                                        collection, binding, version
                                    ),
                                    **(
                                        {
                                            "type": binding["type"],
                                            "measure": binding["measure"],
                                        }
                                        if binding["type"]
                                        in ("integer", "money", "quantity")
                                        else {}
                                    ),
                                )
                            )
                            if (
                                timed(binding.get("measure"))
                                and readings[-1]["value"] is not None
                            ):
                                sample = delivery_intent.cell_observation(
                                    collection, binding
                                )
                                if sample:
                                    readings[-1].update(sample)
                                else:
                                    readings[-1]["value"] = None
                        if cursor and has_samples:
                            stamps = [
                                [r["id"], r.get("observedAtMs")]
                                + (
                                    [
                                        [
                                            r["incident"][k]
                                            for k in (
                                                "id",
                                                "recoveredVersion",
                                                "acknowledgedAtMs",
                                                "canAcknowledge",
                                            )
                                        ] + [r['incident'].get('job')]
                                    ]
                                    if "incident" in r
                                    else []
                                )
                                + (
                                    [r.get("firstObservedAtMs"), r.get("sampleCount")]
                                    if "window" in r["measure"]
                                    else []
                                )
                                + (
                                    [r["version"]]
                                    if r["measure"]["provenance"] == "publisher"
                                    else []
                                )
                                for r in readings
                                if timed(r.get("measure"))
                            ]
                            cursor = hashlib.sha256(
                                encode([cursor, stamps])
                            ).hexdigest()
                            if query["since"] == [cursor] and conditional:
                                self.db.commit()
                                return self.reply(204, b"", "application/octet-stream")
                        if readings:
                            workspace["readings"] = readings
                        r = image.resolve(selected["resource"])
                        app = json.loads(r.read(0, r.size))
                    elif (
                        key.startswith("surface:")
                        or "surface" in parse_qs(url.query)
                        or parse_qs(url.query).get("view") == ["offers"]
                    ):
                        raise Denied(403)
                    self.db.commit()
                    if parse_qs(url.query).get("view") == ["readings"]:
                        if not workspace:
                            raise Denied(403)
                        return self.reply(
                            200,
                            dict(
                                principal=self.user,
                                pin=self.pin,
                                revision=r.revision,
                                app=app["id"],
                                readings=workspace.get("readings", []),
                                **({"cursor": cursor} if cursor else {}),
                            ),
                        )
                    return self.reply(
                        200,
                        {
                            "schema": SCHEMA,
                            "app": app,
                            **workspace,
                            **({'legacySave':delivery_intent.DEFAULT_SAVE} if app['kind'] in delivery_intent.DOCUMENTS | delivery_intent.TEXT_DOCUMENTS and delivery_intent.SAVE_INTENT not in app.get('intent',{}).get('extensions',{}) else {}),
                            **({'legacyCommands': delivery_intent.COMMANDS} if app['kind'] in delivery_intent.DOCUMENTS and not app.get('intent',{}).get('groups') else {}),
                            "apps": apps[:100],
                            "more": len(apps) > 100,
                            "offset": offset,
                            "principal": self.user,
                            "revision": r.revision,
                            "generation": image.head,
                            "pin": self.pin,
                        },
                    )
                if not any(f["path"] == rel for f in app["files"]):
                    raise Denied(404)
                r = image.resolve("file:" + name + ":" + rel)
                lo = 0
                hi = r.size
                headers = {"Accept-Ranges": "bytes"}
                if "Range" in self.headers:
                    m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers["Range"])
                    if not m:
                        raise Denied(416)
                    lo = int(m[1])
                    hi = min(hi, int(m[2]) + 1 if m[2] else hi)
                    if not lo < hi:
                        raise Denied(416)
                    headers["Content-Range"] = f"bytes {lo}-{hi - 1}/{r.size}"
                if hi - lo > 1048576:
                    raise Denied(416)
                mime = (
                    "image/png" if rel.endswith(".png") else "text/plain; charset=utf-8"
                )
                return self.reply(
                    206 if "Range" in self.headers else 200,
                    r.read(lo, hi - lo),
                    mime,
                    **headers,
                )
        if self.user == "guest" or rel or capability != kind:
            raise Denied(403)
        if op == "invoke" and name == kind == "draw" and self.command == "POST":
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= 1200000:
                raise Denied(413)
            try:
                body = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                raise Denied(400) from None
            if (
                not isinstance(body, dict)
                or set(body) != {"principal", "revision", "operation", "args"}
                or not isinstance(body["args"], dict)
                or not isinstance(body["operation"], str)
            ):
                raise Denied(400)
            if self.user == "guest" or body["principal"] != self.user:
                raise Denied(403)
            with Image(self.server.root / (self.pin + ".ozro"), pin=self.pin) as image:
                revision = image.resolve(key).revision
            if body["revision"] != revision:
                raise Denied(409)
            if not self.db.execute(
                "SELECT 1 FROM grants JOIN apps ON app=id WHERE name=? AND app=? AND capability=? AND pin=?",
                (self.user, name, kind, self.pin),
            ).fetchone():
                raise Denied(403)
            try:
                if body["operation"] == "workflow":
                    from .draw_workflow import plan

                    result = plan(body["args"]["doc"])
                elif body["operation"] in (
                    "create",
                    "list",
                    "read",
                    "save",
                    "history",
                    "share",
                ):
                    result = delivery_boards.invoke(
                        self.db,
                        self.user,
                        name,
                        body["operation"],
                        body["args"],
                        queue=self.server.queue,
                    )
                elif body["operation"] in ("live", "edit", "control"):
                    try:
                        result = delivery_live.invoke(
                            self.server.projection_provider,
                            self.server.root,
                            self.user,
                            self.pin,
                            body["operation"],
                            body["args"],
                            self.server.workers,
                        )
                    except PermissionError:
                        raise Denied(403) from None
                    except OverflowError:
                        raise Denied(413) from None
                    except BlockingIOError:
                        raise Denied(503) from None
                    except Exception:
                        raise Denied(502) from None
                    status, payload = result["status"], result["body"]
                    if status != 200:
                        raise Denied(
                            status if status in (400, 403, 409, 413, 503) else 502
                        ) from None
                    if isinstance(payload, dict):
                        payload = {
                            **payload,
                            "principal": self.user,
                            "revision": revision,
                        }
                    return self.reply(200, payload)
                else:
                    result = delivery_projections.invoke(
                        self.server, self.db, self.user, body["operation"], body["args"]
                    )
                return self.reply(200, result)
            except delivery_boards.BoardError as e:
                raise Denied(e.status) from None
            except delivery_projections.ProjectionError as e:
                raise Denied(e.status) from None
            except ValueError:
                raise Denied(400) from None
        if op == "invoke" and name == kind == "ozagia" and self.command == "POST":
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= MAX:
                raise Denied(413)
            try:
                body = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                raise Denied(400) from None
            if (
                not isinstance(body, dict)
                or set(body) != {"operation", "args", "principal", "revision"}
                or body["principal"] != self.user
            ):
                raise Denied(403)
            with Image(self.server.root / (self.pin + ".ozro"), pin=self.pin) as image:
                revision = image.resolve(key).revision
            if body["revision"] != revision:
                raise Denied(409)
            if not self.server.ozagia or self.user not in self.server.ozagia:
                raise Denied(503)
            if not self.db.execute(
                "SELECT 1 FROM grants JOIN apps ON app=id WHERE name=? AND app=? AND capability=? AND pin=?",
                (self.user, name, kind, self.pin),
            ).fetchone():
                raise Denied(403)
            try:
                result = ozagia_invoke(
                    self.server.ozagia[self.user], body["operation"], body["args"]
                )
            except PermissionError:
                raise Denied(403)
            except ValueError:
                raise Denied(400)
            except Exception:
                raise Denied(502) from None
            return self.reply(result["status"], result["body"])
        if op == "changes" and get:
            after = int(parse_qs(url.query).get("after", ["0"])[0])
            scope = encode([self.user, name]).decode()
            if not 0 <= after < 2**63:
                raise Denied(400)
            return self.reply(
                200,
                [
                    {
                        "cursor": cursor,
                        "point": point,
                        "ref": json.loads(ref),
                        "parents": json.loads(parents),
                    }
                    for cursor, point, ref, parents in self.db.execute(
                        "SELECT seq,point,ref,parents FROM delta_ledger WHERE scope=? AND seq>? ORDER BY seq LIMIT 100",
                        (scope, after),
                    )
                ],
            )
        if op == "invoke" and self.command == "POST" and kind in ("monitor", "report"):
            if kind == "monitor":
                return self.reply(
                    200,
                    {
                        "uptime_seconds": int(time.monotonic() - self.server.started),
                        "threads": threading.active_count(),
                    },
                )
            # The built-in worker receives only the caller's last 256 operation names.
            ops = [
                r[0]
                for r in self.db.execute(
                    "SELECT operation FROM events WHERE name=? ORDER BY id DESC LIMIT 256",
                    (self.user,),
                )
            ]
            if not self.server.workers.acquire(blocking=False):
                raise Denied(503)
            try:
                report = subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-S",
                        "-c",
                        "import collections,json,sys;print(json.dumps(collections.Counter(json.load(sys.stdin))))",
                    ],
                    input=encode(ops),
                    env={},
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError):
                raise Denied(503) from None
            finally:
                self.server.workers.release()
            return self.reply(200, report)
        if (
            op != "state"
            or kind
            not in (
                "notes",
                "contacts",
                "calendar",
                "markdown",
                "records",
                "document",
                "writer",
                "sheets",
                "slides",
                "canvas",
                "draw",
            )
            or self.command not in ("GET", "PUT")
        ):
            raise Denied(403)
        if not get:
            length = int(self.headers.get("Content-Length", "-1"))
            office_state = kind in delivery_intent.DOCUMENTS or kind == 'document'
            state_limit = 1048576 if office_state else MAX
            request_limit = 2 * state_limit + 4096 if office_state else MAX
            if not 0 <= length <= request_limit:
                raise Denied(413)
            body = json.loads(self.rfile.read(length))
            value = body["value"]
            if not isinstance(value, str) or type(body["version"]) != int:
                raise Denied(400)
            if (
                office_state
                and len(value.encode("utf-8")) > 1048576
            ):
                raise Denied(413)
            if office_state:
                try:
                    office = json.loads(value)
                except (ValueError, TypeError):
                    raise Denied(400) from None
                if (
                    not isinstance(office, dict)
                    or not isinstance(office.get("files"), list)
                    or not all(
                        isinstance(item, dict)
                        and isinstance(item.get("name"), str)
                        and item["name"]
                        and "data" in item
                        for item in office["files"]
                    )
                ):
                    raise Denied(400)
            if kind == "slides":
                for item in office["files"]:
                    data = item["data"]
                    if not isinstance(data, dict) or not isinstance(data.get("slides"), list):
                        continue
                    for slide in data["slides"]:
                        if not isinstance(slide, dict) or "motion" not in slide:
                            continue
                        m = slide["motion"]
                        if (
                            type(m) != dict
                            or set(m) != {"effect", "durationMs", "easing"}
                            or m["effect"] not in ("none", "fade", "lift")
                            or type(m["durationMs"]) != int
                            or not 50 <= m["durationMs"] <= 5000
                            or m["easing"] not in ("linear", "smoothstep")
                        ):
                            raise Denied(400)
            if kind in ("contacts", "calendar"):
                items = json.loads(value)
                if not isinstance(items, list) or not all(
                    isinstance(item, dict)
                    and all(isinstance(item.get(k), str) for k in ("label", "value"))
                    for item in items
                ):
                    raise Denied(400)
            if kind=='document' and not {'principal','revision'} <= body.keys():
                raise Denied(400)
            if body.get("principal", self.user) != self.user:
                raise Denied(403)
            if kind == "records" or "revision" in body:
                with Image(
                    self.server.root / (self.pin + ".ozro"), pin=self.pin
                ) as image:
                    manifest = image.resolve(key)
                    if body.get("revision", manifest.revision) != manifest.revision:
                        raise Denied(409)
                    app = json.loads(manifest.read(0, manifest.size))
            self.db.execute("BEGIN IMMEDIATE")
            if not self.db.execute(
                "SELECT 1 FROM grants JOIN apps ON id=app WHERE name=? AND app=? AND capability=? AND pin=?",
                (self.user, name, kind, self.pin),
            ).fetchone():
                self.db.rollback()
                raise Denied(403)
        version, current = self.db.execute(
            "SELECT version,value FROM state WHERE name=? AND app=?", (self.user, name)
        ).fetchone() or (0, "")
        if not get:
            if version != body["version"]:
                self.db.rollback()
                raise Denied(409)
            if kind == "records":
                try:
                    delivery_records.records(app, value, current)
                except (ValueError, TypeError, KeyError, RecursionError):
                    self.db.rollback()
                    raise Denied(422) from None
            scope = encode([self.user, name]).decode()
            review_receipt={}
            if kind in ('writer','document') and any(isinstance(f['data'],dict) and isinstance(f['data'].get('suggestions'),list) and f['data']['suggestions'] for f in office['files']):
                # Attest only to the submitting session and complete snapshot.
                review_receipt={'reviewSubmitter':self.user}
            parent = self.db.execute(
                "SELECT point FROM delta_ledger WHERE scope=? ORDER BY seq DESC LIMIT 1",
                (scope,),
            ).fetchone()
            point = Ledger._insert(
                self.db,
                scope,
                "org.ozma.delivery.state/1",
                {
                    "version": version + 1,
                    "base": version,
                    "pin": self.pin,
                    "sha256": hashlib.sha256(value.encode()).hexdigest(),
                    **review_receipt,
                },
                parent or (),
            )
            self.server.queue.enqueue(
                "delivery.state",
                encode({"point": point, "scope": scope, "version": version + 1}),
                message_id=point,
                db=self.db,
            )
            version += 1
            current = value
            if (
                kind == "document"
                and self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='count_sources'"
                ).fetchone()
            ):
                for (measure,) in self.db.execute(
                    "SELECT measure FROM count_sources WHERE app=? AND pin=? AND revision=?",
                    (name, self.pin, delivery_intent.DATA_REVISION),
                ):
                    total = delivery_intent.workspace_snapshot(
                        office, dict(type="integer", measure=measure), version
                    )
                    self.db.execute(
                        "INSERT OR REPLACE INTO count_summary VALUES(?,?,?,?,?,?,?,?)",
                        (
                            self.user,
                            name,
                            measure,
                            self.pin,
                            delivery_intent.DATA_REVISION,
                            version,
                            point,
                            total,
                        ),
                    )
            self.db.execute(
                "INSERT OR REPLACE INTO state VALUES(?,?,?,?)",
                (self.user, name, version, value),
            )
            self.db.commit()
        self.reply(200, {"version": version, "value": current})


class Host(ThreadingHTTPServer):
    def __init__(
        self,
        root,
        port,
        *,
        tls=None,
        ozagia=None,
        projection_provider=None,
        workspace_routes=None,
    ):
        from .workspace_routes import ReadingRoutes

        self.reading_routes = ReadingRoutes(root, workspace_routes)
        Ledger(root / "host.sqlite")
        self.queue = OzmaQueue(root / "host.sqlite")
        with closing(connect(root)) as db:
            delivery_boards.ensure(db)
            delivery_live.ensure(db)
        with closing(connect(root)) as db:
            db.execute(
                "CREATE INDEX IF NOT EXISTS delivery_scope ON delta_ledger(scope,seq)"
            )
        self.scheme = "https://" if tls else "http://"
        self.workers = threading.BoundedSemaphore(2)
        self.audit_lock = threading.Lock()
        self.root = root.resolve()
        if ozagia is not None:
            if not isinstance(ozagia, dict):
                raise ValueError("invalid Ozagia bindings")
            ports = []
            for principal, value in ozagia.items():
                if (
                    not isinstance(principal, str)
                    or not isinstance(value, dict)
                    or set(value) != {"port", "token", "execute"}
                    or type(value["port"]) is not int
                    or not 1 <= value["port"] <= 65535
                    or not isinstance(value["token"], str)
                    or not re.fullmatch(r"[A-Za-z0-9._~-]{1,256}", value["token"])
                    or type(value["execute"]) is not bool
                ):
                    raise ValueError("invalid Ozagia binding")
                ports.append(value["port"])
            if len(ports) != len(set(ports)):
                raise ValueError("duplicate Ozagia ports")
        if projection_provider is not None and (
            not Path(os.fspath(projection_provider)).is_absolute()
            or not Path(os.fspath(projection_provider)).is_file()
            or not os.access(os.fspath(projection_provider), os.X_OK)
        ):
            raise ValueError("projection provider must be an executable absolute path")
        self.projection_provider = projection_provider
        self.ozagia = ozagia
        self.started = time.monotonic()
        self.slots = threading.BoundedSemaphore(8)
        self.assets = {}

        def asset(name):
            body = (ASSETS / name).read_bytes()
            url = "/static/" + hashlib.sha256(body).hexdigest() + "/" + name
            self.assets[url] = (body, mimetypes.guess_type(name)[0])
            return url

        styles = "".join(
            f'<link rel="stylesheet" href="{asset(name)}">'
            for name in (
                "suite.css",
                "forms.css",
                "office.css",
                "sheets.css",
                "design.css",
                "draw.css",
                "live.css",
                "boards.css",
                "ozagia.css",
                "admin.css",
            )
        )
        scripts = "".join(
            f'<script defer src="{asset(name)}"></script>'
            for name in (
                "offline.js",
                "forms.js",
                "grid_ops.js",
                "sheets.js",
                "temporal.js",
                "scene.js",
                "scene_sequence.js",
                "design.js",
                "drawio.js",
                "lenses.js",
                "draw.js",
                "boards.js",
                "graphio.js",
                "proposals.js",
                "live.js",
                "projections.js",
                "command_bar.js",
                "workspace.js",
                "review.js",
                "shape_ops.js",
                "office_parts.js",
                "office_exchange.js",
                "writer_ops.js",
                "text_anchors.js",
                "suggestions.js",
                "office.js",
                "ozagia.js",
                "admin.js",
                "suite.js",
            )
        )
        self.shell = f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Ozma</title>{styles}<div id="app"></div>{scripts}</html>'.encode()
        self.worker = (
            b"const FILES="
            + encode(list(self.assets))
            + b";\n"
            + (ASSETS / "sw.js").read_bytes()
        )
        super().__init__(("127.0.0.1", port), Handler)
        if tls:
            self.socket = tls.wrap_socket(
                self.socket, server_side=True, do_handshake_on_connect=False
            )

    def server_close(self):
        self.reading_routes.close()
        super().server_close()

    def process_request(self, request, address):
        request.settimeout(5)
        self.slots.acquire()
        super().process_request(request, address)

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    for task in (
        "init",
        "serve",
        "admit",
        "revoke",
        "bundle",
        "projection-policy",
        "admin-policy",
        "stage-provider",
    ):
        p = sub.add_parser(task)
        p.add_argument("root", type=Path)
        if task == "init":
            p.add_argument("--count", type=int, default=10)
        elif task == "serve":
            p.add_argument("--port", type=int, default=8080)
            p.add_argument("--cert")
            p.add_argument("--key")
            p.add_argument("--ozagia-config", type=Path)
            p.add_argument("--projection-provider")
            p.add_argument("--workspace-routes", type=Path)
        elif task == "revoke":
            p.add_argument("--user", required=True)
            p.add_argument("--app", required=True)
            p.add_argument("--surface")
        elif task == "stage-provider":
            p.add_argument("image", type=Path)
            p.add_argument("--pin", required=True)
            p.add_argument("--workspace", required=True)
        elif task == "bundle":
            p.add_argument("manifest", type=Path)
        elif task == "projection-policy":
            p.add_argument("--user", required=True)
            p.add_argument("--edit", action="store_true")
            p.add_argument("--control", action="store_true")
        elif task == "admin-policy":
            p.add_argument("--user", required=True)
            p.add_argument("--queue", action="store_true")
            p.add_argument("--schedule", action="store_true")
            p.add_argument("--reconcile", action="store_true")
        else:
            p.add_argument("image", type=Path)
            p.add_argument("--pin", required=True)
            p.add_argument("--app", action="append", required=True)
            p.add_argument("--user", action="append", required=True)
            p.add_argument("--capability", choices=KINDS, action="append", default=[])
    a = parser.parse_args()
    if a.action == "init":
        print(json.dumps(init(a.root, a.count)))
    elif a.action == "admit":
        admit(a.root, a.image, a.pin, a.app, a.user, capabilities=a.capability)
    elif a.action == "stage-provider":
        stage_provider(a.root, a.image, a.pin, a.workspace)
    elif a.action == "bundle":
        print(json.dumps(bundle(a.root, json.loads(a.manifest.read_text()))))
    elif a.action == "projection-policy":
        with closing(connect(a.root)) as db:
            delivery_live.ensure(db)
            db.execute("BEGIN IMMEDIATE")
            if any(
                not db.execute(
                    "SELECT 1 FROM grants WHERE name=? AND app=? AND capability=app",
                    (a.user, app),
                ).fetchone()
                for app in ("notes", "draw")
            ):
                db.rollback()
                parser.error("user must have notes and draw capabilities")
            db.execute(
                "INSERT INTO live_policy VALUES(?,1,?,?) ON CONFLICT(name) DO UPDATE SET generation=generation+1,edit=excluded.edit,control=excluded.control",
                (a.user, int(a.edit), int(a.control)),
            )
            db.commit()
    elif a.action == "admin-policy":
        from .ozmaqueue_schedule import OzmaQueueSchedule
        from .ozmaqueue_actions import OzmaQueueActions

        queue = OzmaQueue(a.root / "host.sqlite")
        OzmaQueueSchedule(queue)
        OzmaQueueActions(queue)
        with closing(connect(a.root)) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS admin_policy(
                    name TEXT PRIMARY KEY,pin TEXT NOT NULL,queue INTEGER NOT NULL,
                    schedule INTEGER NOT NULL,reconcile INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_log(
                    seq INTEGER PRIMARY KEY,actor TEXT,operation TEXT,target TEXT,at INTEGER
                );
                CREATE TRIGGER IF NOT EXISTS admin_grant_policy_cleanup_insert
                AFTER INSERT ON grants BEGIN
                    DELETE FROM admin_policy WHERE name=NEW.name AND (
                        NEW.app='admin' OR NOT EXISTS (
                            SELECT 1 FROM grants g JOIN apps a ON a.id=g.app
                            WHERE g.name=NEW.name AND a.id='admin'
                              AND g.capability='admin' AND a.kind='admin'
                        )
                    );
                END;
                CREATE TRIGGER IF NOT EXISTS admin_grant_policy_cleanup_update
                AFTER UPDATE ON grants BEGIN
                    DELETE FROM admin_policy WHERE name IN (OLD.name,NEW.name) AND (
                        OLD.app='admin' OR NEW.app='admin' OR NOT EXISTS (
                            SELECT 1 FROM grants g JOIN apps a ON a.id=g.app
                            WHERE g.name=admin_policy.name AND a.id='admin'
                              AND g.capability='admin' AND a.kind='admin'
                        )
                    );
                END;
                CREATE TRIGGER IF NOT EXISTS admin_grant_policy_cleanup_delete
                AFTER DELETE ON grants WHEN OLD.app='admin' BEGIN
                    DELETE FROM admin_policy WHERE name=OLD.name;
                END;
                CREATE TRIGGER IF NOT EXISTS admin_app_policy_cleanup_insert
                AFTER INSERT ON apps WHEN NEW.id='admin' BEGIN
                    DELETE FROM admin_policy;
                END;
                CREATE TRIGGER IF NOT EXISTS admin_app_policy_cleanup_update
                AFTER UPDATE ON apps WHEN OLD.id='admin' OR NEW.id='admin' BEGIN
                    DELETE FROM admin_policy;
                END;
                CREATE TRIGGER IF NOT EXISTS admin_app_policy_cleanup_delete
                AFTER DELETE ON apps WHEN OLD.id='admin' BEGIN
                    DELETE FROM admin_policy;
                END;
                """
            )
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT a.pin FROM grants g JOIN apps a ON a.id=g.app "
                "WHERE g.name=? AND a.id='admin' AND g.capability='admin' AND a.kind='admin'",
                (a.user,),
            ).fetchone()
            if a.user == "guest" or not row:
                db.rollback()
                parser.error("user must have admin capability")
            db.execute(
                "INSERT OR REPLACE INTO admin_policy VALUES(?,?,?,?,?)",
                (a.user, row[0], int(a.queue), int(a.schedule), int(a.reconcile)),
            )
            db.execute(
                "INSERT INTO admin_log(actor,operation,target,at) VALUES(?,?,?,?)",
                ("local", "config", a.user, int(time.time())),
            )
            db.commit()
    elif a.action == "revoke":
        with closing(connect(a.root)) as db:
            db.execute("BEGIN IMMEDIATE")
            if a.surface:
                row = db.execute(
                    "SELECT id FROM apps WHERE resource=?",
                    ("surface:" + identifier(a.app) + ":" + identifier(a.surface),),
                ).fetchone()
                if not row:
                    parser.error("unknown workspace surface")
                a.app = row[0]
            db.execute("DELETE FROM grants WHERE name=? AND app=?", (a.user, a.app))
            db.execute(
                "UPDATE users SET home=coalesce((SELECT min(app) FROM grants JOIN apps ON id=app WHERE name=? AND resource NOT LIKE 'surface:%'),home) WHERE name=? AND home=?",
                (a.user, a.user, a.app),
            )
            db.commit()
    else:
        tls = None
        if a.cert or a.key:
            import ssl

            if not (a.cert and a.key):
                parser.error("provide both --cert and --key")
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_3
            tls.load_cert_chain(a.cert, a.key)
        bindings = None
        if a.ozagia_config:
            bindings = json.loads(a.ozagia_config.read_text())

        with Host(
            a.root,
            a.port,
            tls=tls,
            ozagia=bindings,
            projection_provider=a.projection_provider,
            workspace_routes=a.workspace_routes,
        ) as host:
            print(
                json.dumps({"url": f"{host.scheme}127.0.0.1:{host.server_port}"}),
                flush=True,
            )
            host.serve_forever()


if __name__ == "__main__":
    main()
