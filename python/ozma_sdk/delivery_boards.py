# SPDX-License-Identifier: MIT
"""SQLite-backed collaborative boards for draw apps."""

import hashlib
import json
import math
import re
import secrets

from .delta_ledger import Ledger


class BoardError(Exception):
    def __init__(self, status, message="board request failed"):
        super().__init__(message)
        self.status = status


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS boards (
        app TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, owner TEXT NOT NULL,
        version INTEGER NOT NULL, doc TEXT NOT NULL, PRIMARY KEY(app,id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS board_members (
        app TEXT NOT NULL, board TEXT NOT NULL, user TEXT NOT NULL,
        PRIMARY KEY(app,board,user))""")
    db.execute("""CREATE TABLE IF NOT EXISTS board_revisions (
        app TEXT NOT NULL, board TEXT NOT NULL, version INTEGER NOT NULL,
        actor TEXT NOT NULL, doc TEXT NOT NULL, point TEXT NOT NULL,
        PRIMARY KEY(app,board,version))""")


def _doc(doc):
    try:
        raw = json.dumps(
            doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        if len(raw) > 1048576 or not isinstance(doc, dict):
            raise ValueError()
        nodes, edges, ink = doc.get("nodes"), doc.get("edges"), doc.get("ink")
        if (
            not isinstance(nodes, list)
            or not isinstance(edges, list)
            or not isinstance(ink, list)
            or len(nodes) > 500
            or len(edges) > 500
            or len(ink) > 200
        ):
            raise ValueError()
        ids = set()
        for n in nodes:
            if (
                not isinstance(n, dict)
                or not isinstance(n.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", n["id"])
                or n["id"] in ids
            ):
                raise ValueError()
            ids.add(n["id"])
            for k in ("x", "y", "w", "h"):
                v = n.get(k)
                if (
                    isinstance(v, bool)
                    or not isinstance(v, (int, float))
                    or not math.isfinite(v)
                    or abs(v) > 1000000
                ):
                    raise ValueError()
            if n["w"] < 0 or n["h"] < 0:
                raise ValueError()
            sem = n.get("semantic")
            if sem is not None and (
                not isinstance(sem, dict)
                or any(
                    not isinstance(sem.get(k), str)
                    for k in ("type", "resource", "revision")
                )
                or not isinstance(sem.get("properties"), dict)
            ):
                raise ValueError()
        eids = set()
        for e in edges:
            if (
                not isinstance(e, dict)
                or not isinstance(e.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", e["id"])
                or e["id"] in eids
                or e["id"] in ids
                or e.get("from") not in ids
                or e.get("to") not in ids
            ):
                raise ValueError()
            eids.add(e["id"])
        for stroke in ink:
            if not isinstance(stroke, list) or len(stroke) > 2000:
                raise ValueError()
            for p in stroke:
                if (
                    not isinstance(p, (list, tuple))
                    or len(p) != 2
                    or any(
                        isinstance(v, bool)
                        or not isinstance(v, (int, float))
                        or not math.isfinite(v)
                        for v in p
                    )
                ):
                    raise ValueError()
        return json.dumps(
            doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError, OverflowError):
        raise BoardError(400, "invalid board document")


def invoke(db, user, app, operation, args, *, queue=None):
    ensure(db)

    def grant(name):
        return (
            db.execute(
                "SELECT 1 FROM grants WHERE name=? AND app=? AND capability=?",
                (name, app, "draw"),
            ).fetchone()
            is not None
        )

    if not grant(user):
        raise BoardError(403)
    if operation == "create":
        title = args.get("title")
        encoded = _doc(args.get("doc"))
        if not isinstance(title, str) or not 1 <= len(title) <= 128:
            raise BoardError(400)
        ident = secrets.token_urlsafe(18)
        db.execute("BEGIN IMMEDIATE")
        try:
            if not grant(user):
                raise BoardError(403)
            db.execute(
                "INSERT INTO boards VALUES(?,?,?,?,?,?)",
                (app, ident, title, user, 1, encoded),
            )
            digest = hashlib.sha256(encoded.encode()).hexdigest()
            point = Ledger._insert(
                db,
                f"{app}:{ident}",
                "board.snapshot",
                {"version": 1, "actor": user, "sha256": digest},
                (),
            )
            db.execute(
                "INSERT INTO board_revisions VALUES(?,?,?,?,?,?)",
                (app, ident, 1, user, encoded, point),
            )
            if queue:
                queue.enqueue(
                    "board.changed",
                    json.dumps(
                        dict(app=app, id=ident, version=1, point=point)
                    ).encode(),
                    message_id=point,
                    db=db,
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {
            "id": ident,
            "version": 1,
            "doc": json.loads(encoded),
            "title": title,
            "owner": user,
        }
    if operation == "list":
        return {
            "boards": [
                {"id": i, "title": t, "owner": o, "version": v}
                for i, t, o, v in db.execute(
                    "SELECT b.id,b.title,b.owner,b.version FROM boards b WHERE b.app=? AND (b.owner=? OR EXISTS(SELECT 1 FROM board_members m WHERE m.app=b.app AND m.board=b.id AND m.user=?)) ORDER BY b.id LIMIT 200",
                    (app, user, user),
                )
            ]
        }
    ident = args.get("id")
    row = db.execute(
        "SELECT title,owner,version,doc FROM boards WHERE app=? AND id=?", (app, ident)
    ).fetchone()
    if not row:
        raise BoardError(404)
    title, owner, version, doc = row
    member = user == owner or bool(
        db.execute(
            "SELECT 1 FROM board_members WHERE app=? AND board=? AND user=?",
            (app, ident, user),
        ).fetchone()
    )
    if operation == "share":
        if user != owner:
            raise BoardError(403)
        target = args.get("user")
        allow = args.get("allow")
        if not isinstance(target, str) or type(allow) is not bool:
            raise BoardError(400)
        db.execute("BEGIN IMMEDIATE")
        try:
            if not grant(user) or (allow and not grant(target)):
                raise BoardError(403)
            if allow:
                db.execute(
                    "INSERT OR IGNORE INTO board_members VALUES(?,?,?)",
                    (app, ident, target),
                )
            else:
                db.execute(
                    "DELETE FROM board_members WHERE app=? AND board=? AND user=?",
                    (app, ident, target),
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"ok": True}
    if not member:
        raise BoardError(403)
    if operation == "read":
        rev = args.get("version")
        if rev is not None:
            snapshot = db.execute(
                "SELECT doc FROM board_revisions WHERE app=? AND board=? AND version=?",
                (app, ident, rev),
            ).fetchone()
            if not snapshot:
                raise BoardError(404)
            doc = snapshot[0]
        names = [owner] + [
            r[0]
            for r in db.execute(
                "SELECT user FROM board_members WHERE app=? AND board=?", (app, ident)
            )
        ]
        return {
            "id": ident,
            "title": title,
            "owner": owner,
            "doc": json.loads(doc),
            "version": rev or version,
            "members": names,
        }
    if operation == "history":
        return {
            "changes": [
                {"version": v, "actor": a, "point": p}
                for v, a, p in db.execute(
                    "SELECT version,actor,point FROM board_revisions WHERE app=? AND board=? ORDER BY version DESC LIMIT 100",
                    (app, ident),
                )
            ]
        }
    if operation == "save":
        encoded = _doc(args.get("doc"))
        expected = args.get("version")
        if type(expected) is not int:
            raise BoardError(400)
        db.execute("BEGIN IMMEDIATE")
        try:
            current = db.execute(
                "SELECT version FROM boards WHERE app=? AND id=?", (app, ident)
            ).fetchone()
            if not grant(user):
                raise BoardError(403)
            member = user == owner or bool(
                db.execute(
                    "SELECT 1 FROM board_members WHERE app=? AND board=? AND user=?",
                    (app, ident, user),
                ).fetchone()
            )
            if not member:
                raise BoardError(403)
            if not current or current[0] != expected:
                raise BoardError(409)
            v = expected + 1
            parent = db.execute(
                "SELECT point FROM board_revisions WHERE app=? AND board=? AND version=?",
                (app, ident, expected),
            ).fetchone()
            digest = hashlib.sha256(encoded.encode()).hexdigest()
            point = Ledger._insert(
                db,
                f"{app}:{ident}",
                "board.snapshot",
                {"version": v, "actor": user, "sha256": digest},
                (parent[0],) if parent else (),
            )
            db.execute(
                "UPDATE boards SET version=?,doc=? WHERE app=? AND id=?",
                (v, encoded, app, ident),
            )
            db.execute(
                "INSERT INTO board_revisions VALUES(?,?,?,?,?,?)",
                (app, ident, v, user, encoded, point),
            )
            if queue:
                queue.enqueue(
                    "board.changed",
                    json.dumps(
                        dict(app=app, id=ident, version=v, point=point)
                    ).encode(),
                    message_id=point,
                    db=db,
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {
            "id": ident,
            "version": v,
            "doc": json.loads(encoded),
            "title": title,
            "owner": owner,
        }
    raise BoardError(400, "unknown operation")
