"""Persistent, authorized navigation selections for visible program models."""

import hashlib
import json
import sqlite3

from .widget_intent import PROFILE, identifier, validate_records
from .widget_models import validate_model


class SelectionStore:
    """SQLite storage for coordinates only; model content is never persisted."""

    def __init__(self, db, principal_for_session, authorize):
        if not callable(principal_for_session) or not callable(authorize):
            raise ValueError("principal resolver and authorizer are required")
        self.db = db if isinstance(db, sqlite3.Connection) else sqlite3.connect(db)
        self.principal_for_session = principal_for_session
        self.authorize = authorize
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS program_selection ("
            "principal TEXT NOT NULL, app_id TEXT NOT NULL, revision TEXT NOT NULL,"
            "widget_key TEXT NOT NULL, model_digest TEXT NOT NULL, selection TEXT NOT NULL,"
            "PRIMARY KEY(principal,app_id,revision,widget_key))"
        )

    def _scope(self, session, records, key, model, action):
        admitted = validate_records(records)
        app = admitted["application"]
        principal = self.principal_for_session(session)
        if not isinstance(principal, str) or not principal:
            raise PermissionError("session has no principal")
        identifier(key)
        nodes = admitted["intent"]["extensions"][PROFILE]["nodes"]
        node = next((n for n in nodes if n["id"] == key), None)
        kind = {"table": "table", "tree": "tree", "text-area": "document"}
        checked = validate_model(model)
        visible = {
            c["id"]
            for c in admitted["intent"]["content"]
            if c["visibility"] == ["visible"]
        }
        if (
            node is None
            or key not in visible
            or kind.get(node["role"]) != checked["type"]
        ):
            raise ValueError("selection requires a visible matching model")
        if self.authorize(principal, action, app["app_id"], key) is not True:
            raise PermissionError("selection access not authorized")
        encoded = json.dumps(
            checked, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return principal, app["app_id"], str(app["revision"]), digest, checked

    @staticmethod
    def _selection(model, value):
        if not isinstance(value, dict):
            raise ValueError("selection must be a coordinate object")
        if model["type"] == "table":
            if set(value) != {"row", "column"} or any(
                type(value[k]) is not int for k in value
            ):
                raise ValueError("invalid table coordinate")
            if not 0 <= value["row"] < len(model["rows"]) or not 0 <= value[
                "column"
            ] < len(model["columns"]):
                raise ValueError("table coordinate out of range")
        elif model["type"] == "tree":
            ids = set()

            def collect(nodes):
                for n in nodes:
                    ids.add(n["id"])
                    collect(n["children"])

            collect(model["nodes"])
            if (
                set(value) != {"id"}
                or not isinstance(value["id"], str)
                or value["id"] not in ids
            ):
                raise ValueError("invalid tree selection")
        else:
            if set(value) != {"paragraph", "run"} or any(
                type(value[k]) is not int for k in value
            ):
                raise ValueError("invalid document coordinate")
            if not 0 <= value["paragraph"] < len(model["paragraphs"]) or not 0 <= value[
                "run"
            ] < len(model["paragraphs"][value["paragraph"]]):
                raise ValueError("document coordinate out of range")
        return dict(value)

    def save(self, session, records, key, model, selection):
        if self.db.in_transaction:
            raise ValueError("selection requires independent transaction")
        principal, app, revision, digest, checked = self._scope(
            session, records, key, model, "write"
        )
        value = self._selection(checked, selection)
        self.db.execute(
            "INSERT INTO program_selection VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(principal,app_id,revision,widget_key) DO UPDATE SET model_digest=excluded.model_digest,selection=excluded.selection",
            (
                principal,
                app,
                revision,
                key,
                digest,
                json.dumps(value, separators=(",", ":")),
            ),
        )
        self.db.commit()

    def load(self, session, records, key, model):
        principal, app, revision, digest, checked = self._scope(
            session, records, key, model, "read"
        )
        row = self.db.execute(
            "SELECT model_digest,selection FROM program_selection WHERE principal=? AND app_id=? AND revision=? AND widget_key=?",
            (principal, app, revision, key),
        ).fetchone()
        if row is None or row[0] != digest:
            return None
        try:
            return self._selection(checked, json.loads(row[1]))
        except (ValueError, TypeError, json.JSONDecodeError):
            return None
