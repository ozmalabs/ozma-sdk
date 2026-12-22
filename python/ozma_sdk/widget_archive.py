# SPDX-License-Identifier: MIT
"""Private, versioned local store and explicitly-authorized widget archives."""

import stat
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from .widget_models import validate_model

MAX_DOCUMENTS = 128
MAX_BYTES = 2 * 1024 * 1024
MAX_ID = 256
_SCHEMA = "org.ozma.widget-archive/1"


def _navigation(nav):
    if nav is None:
        return None
    if not isinstance(nav, dict) or set(nav) - {"route", "document", "selection"}:
        raise ValueError("invalid navigation")
    return {key: _text(value, "navigation id") for key, value in nav.items()}


def _text(value, label):
    if (
        type(value) is not str
        or not value
        or len(value.encode("utf-8")) > MAX_ID
        or "\0" in value
    ):
        raise ValueError("invalid " + label)
    return value


class DocumentStore:
    """SQLite store for one principal/application; database must be in a trusted directory."""

    def __init__(self, path, principal, app_id):
        self.path = Path(path)
        self.principal = _text(principal, "principal")
        self.app_id = _text(app_id, "app_id")
        if not self.path.parent.is_dir() or self.path.is_symlink():
            raise ValueError("store path must be in an existing trusted directory")
        if not self.path.exists():
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        info = self.path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
        ):
            raise PermissionError("private document store required")
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        self.db.execute("PRAGMA trusted_schema=OFF")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES)
        self.db.executescript("""CREATE TABLE IF NOT EXISTS scope(principal TEXT NOT NULL, app_id TEXT NOT NULL, PRIMARY KEY(principal,app_id));
            CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, version INTEGER NOT NULL, body TEXT NOT NULL, predecessor TEXT);
            CREATE TABLE IF NOT EXISTS navigation(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);""")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            rows = self.db.execute("SELECT principal,app_id FROM scope").fetchall()
            if rows and rows != [(self.principal, self.app_id)]:
                raise ValueError("store scope mismatch")
            if not rows:
                self.db.execute(
                    "INSERT INTO scope VALUES(?,?)", (self.principal, self.app_id)
                )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def edit(self, document_id, proposal, expected_version, authorize):
        from .widget_edit import propose_edit

        current = self.load(document_id)
        if not current or current["version"] != expected_version:
            raise ValueError("stale document version")
        result = propose_edit(
            current["model"],
            proposal,
            lambda request: authorize(
                self.principal, self.app_id, document_id, request
            ),
        )
        return self.save(document_id, result, expected_version)

    def save(self, document_id, model, expected_version):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            version = self._save_locked(document_id, model, expected_version)
            self.db.commit()
            return version
        except BaseException:
            self.db.rollback()
            raise

    def _save_locked(self, document_id, model, expected_version):
        if not self.db.in_transaction:
            raise RuntimeError("write transaction required")
        ident = _text(document_id, "document id")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a nonnegative integer")
        value = validate_model(model)
        body = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        row = self.db.execute(
            "SELECT version,body FROM documents WHERE id=?", (ident,)
        ).fetchone()
        actual = row[0] if row else 0
        if actual != expected_version:
            raise ValueError("stale document version")
        if row and value["revision"] <= json.loads(row[1])["revision"]:
            raise ValueError("stale model revision")
        version = actual + 1
        if (
            not actual
            and self.db.execute("SELECT count(*) FROM documents").fetchone()[0]
            >= MAX_DOCUMENTS
        ):
            raise ValueError("too many documents")
        if (
            self.db.execute(
                "SELECT coalesce(sum(length(cast(body as blob))),0) FROM documents WHERE id!=?",
                (ident,),
            ).fetchone()[0]
            + len(body.encode())
            > MAX_BYTES - 65536
        ):
            raise ValueError("document budget exceeded")
        predecessor = hashlib.sha256(row[1].encode()).hexdigest() if row else None
        self.db.execute(
            "INSERT INTO documents VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,body=excluded.body,predecessor=excluded.predecessor",
            (ident, version, body, predecessor),
        )
        return version

    def load(self, document_id):
        row = self.db.execute(
            "SELECT version,body FROM documents WHERE id=?",
            (_text(document_id, "document id"),),
        ).fetchone()
        return (
            None
            if row is None
            else {"version": row[0], "model": validate_model(json.loads(row[1]))}
        )

    def export(self, path, *, authorize=False, active_navigation=None):
        """Write a new bounded OzmaPack archive. Export requires explicit authorization."""
        if authorize is not True:
            raise PermissionError("explicit export authorization required")
        self.db.execute("BEGIN")
        try:
            docs = [
                {
                    "id": i,
                    "version": v,
                    "model": validate_model(json.loads(b)),
                    "predecessor": previous,
                }
                for i, v, b, previous in self.db.execute(
                    "SELECT id,version,body,predecessor FROM documents ORDER BY id LIMIT 129"
                )
            ]
            if len(docs) > MAX_DOCUMENTS:
                raise ValueError("too many documents")
            nav = (
                self.navigation()
                if active_navigation is None
                else _navigation(active_navigation)
            )
        finally:
            self.db.rollback()
        payload = {
            "schema": _SCHEMA,
            "principal": self.principal,
            "app_id": self.app_id,
            "documents": docs,
            "active_navigation": nav,
        }
        raw = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        if len(raw) > MAX_BYTES:
            raise ValueError("archive too large")
        from .ozmapack import Package

        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / "archive"
            from .ozmapack_ro import export

            with Package.create(
                Path(tmp) / "source", package_id="org.ozma.widget-archive"
            ) as pack:
                with pack.workspace(expected=pack.head) as tx:
                    tx.put("widget-archive", raw, rep="native", kind=_SCHEMA)
                pin = export(pack, staged, expected=pack.head)["pin"]
            os.chmod(staged, 0o600)
            os.link(staged, path)
            return pin

    def navigation(self):
        row = self.db.execute("SELECT body FROM navigation WHERE id=1").fetchone()
        return _navigation(json.loads(row[0])) if row else None

    def import_archive(self, path, *, pin, authorize=False, expected_versions=None):
        """Atomically restore only documents whose current versions exactly match supplied bases."""
        if authorize is not True:
            raise PermissionError("explicit import authorization required")
        from .ozmapack_ro import Image

        info = Path(path).lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 4 * MAX_BYTES
            or not isinstance(pin, str)
            or len(pin) != 64
        ):
            raise ValueError("invalid archive")
        with Image(Path(path), pin=pin) as pack:
            pack.verify()
            res = pack.resolve("widget-archive")
            if res.kind != _SCHEMA or res.size > MAX_BYTES:
                raise ValueError("invalid archive resource")
            raw = res.read(0, res.size)
        doc = json.loads(raw)
        if (
            not isinstance(doc, dict)
            or set(doc)
            != {"schema", "principal", "app_id", "documents", "active_navigation"}
            or doc.get("schema") != _SCHEMA
            or doc.get("principal") != self.principal
            or doc.get("app_id") != self.app_id
        ):
            raise ValueError("archive scope mismatch")
        entries = doc.get("documents")
        if not isinstance(entries, list) or len(entries) > MAX_DOCUMENTS:
            raise ValueError("invalid archive document set")
        expected_versions = {} if expected_versions is None else expected_versions
        validated = []
        seen = set()
        for e in entries:
            if not isinstance(e, dict) or set(e) != {
                "id",
                "version",
                "model",
                "predecessor",
            }:
                raise ValueError("invalid archive document")
            ident = _text(e["id"], "document id")
            if (
                ident in seen
                or type(e["version"]) is not int
                or not 1 <= e["version"] < 2**63
            ):
                raise ValueError("invalid archive version")
            seen.add(ident)
            prev = e["predecessor"]
            if (e["version"] == 1 and prev is not None) or (
                e["version"] > 1
                and (
                    not isinstance(prev, str)
                    or len(prev) != 64
                    or any(ch not in "0123456789abcdef" for ch in prev)
                )
            ):
                raise ValueError("invalid predecessor")
            validated.append(
                (
                    ident,
                    e["version"],
                    json.dumps(
                        validate_model(e["model"]),
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    prev,
                )
            )
        if set(expected_versions) != seen or any(
            type(v) is not int or v < 0 for v in expected_versions.values()
        ):
            raise ValueError("exact expected version map required")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for ident, version, body, prev in validated:
                row = self.db.execute(
                    "SELECT version,body,predecessor FROM documents WHERE id=?",
                    (ident,),
                ).fetchone()
                if (row[0] if row else 0) != expected_versions[
                    ident
                ] or version < expected_versions[ident]:
                    raise ValueError("stale document version: " + ident)
                if row and version == row[0]:
                    if row[1] != body or row[2] != prev:
                        raise ValueError("conflicting document: " + ident)
                    continue
                if row and (
                    version != row[0] + 1
                    or hashlib.sha256(row[1].encode()).hexdigest() != prev
                ):
                    raise ValueError("divergent document: " + ident)
                if (
                    row
                    and json.loads(body)["revision"] <= json.loads(row[1])["revision"]
                ):
                    raise ValueError("stale model revision")
            for ident, version, body, prev in validated:
                self.db.execute(
                    "INSERT INTO documents VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,body=excluded.body,predecessor=excluded.predecessor",
                    (ident, version, body, prev),
                )
            count, size = self.db.execute(
                "SELECT count(*),coalesce(sum(length(cast(body as blob))),0) FROM documents"
            ).fetchone()
            if count > MAX_DOCUMENTS or size > MAX_BYTES - 65536:
                raise ValueError("document budget exceeded")
            nav = _navigation(doc.get("active_navigation"))
            self.db.execute("DELETE FROM navigation")
            if nav is not None:
                body = json.dumps(
                    nav,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                self.db.execute(
                    "INSERT INTO navigation VALUES(1,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                    (body,),
                )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
