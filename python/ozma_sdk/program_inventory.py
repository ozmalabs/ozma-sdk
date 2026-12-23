"""SQLite-backed inventory of admitted program controls."""

import json
import sqlite3
from .widget_intent import validate_records
from .program_intent import plan


_TASKS = {
    "verify": ("verified", "program.verify"),
    "archive": ("archived", "program.archive"),
}


class Inventory:
    """Persist one versioned, principal-scoped program control record."""

    def __init__(self, db, records, principal_for_session, authorize):
        if not isinstance(db, sqlite3.Connection):
            raise TypeError("db must be a SQLite connection")
        if not callable(principal_for_session) or not callable(authorize):
            raise TypeError("principal_for_session and authorize must be callable")
        self.db = db
        self.records = validate_records(records)
        self.principal_for_session = principal_for_session
        self.authorize = authorize
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS program_inventory (
                principal TEXT NOT NULL, app_id TEXT NOT NULL, revision TEXT NOT NULL,
                version INTEGER NOT NULL, status TEXT NOT NULL,
                receipt TEXT NOT NULL, PRIMARY KEY (principal, app_id, revision)
            )"""
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS inventory_receipts(principal TEXT, app_id TEXT, revision TEXT, version INTEGER, operation TEXT, PRIMARY KEY(principal,app_id,revision,version))"
        )

    def _record(self, request):
        app = self.records["application"]
        if type(request) != dict or type(request.get("control")) != str:
            raise ValueError("invalid request")
        key = request["control"]
        target = "invoke." + key
        if key not in _TASKS or target not in app["tasks"]:
            raise ValueError("unknown command")
        task = app["tasks"][target]
        expected = dict(
            appId=app["app_id"],
            revision=app["revision"],
            control=key,
            target=target,
            task=task,
            arguments={},
        )
        if task["operation"] != key or json.dumps(
            expected, sort_keys=True
        ) != json.dumps(request, sort_keys=True):
            raise ValueError("unadmitted request")
        return key

    def execute(self, session, request, *, expected_version):
        record = self._record(request)
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a nonnegative integer")
        actor = self.principal_for_session(session)
        if not isinstance(actor, str) or not actor:
            raise PermissionError("session has no principal")
        status, operation = _TASKS[record]
        if self.authorize(actor, operation) is not True:
            raise PermissionError("operation denied")
        app_id, revision = (
            self.records["application"]["app_id"],
            self.records["application"]["revision"],
        )
        # Immediate transaction makes the read/transition/write a SQLite CAS.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute(
                "SELECT version, status FROM program_inventory WHERE principal=? AND app_id=? AND revision=?",
                (actor, app_id, revision),
            ).fetchone()
            facts = {"completed.verify": bool(old and old[1] == "verified")}
            if not any(
                i["id"] == record and i["enabled"]
                for g in plan(self.records, state=facts)
                for i in g["items"]
            ):
                self.db.rollback()
                return False
            if old is None:
                if expected_version != 0 or record != "verify":
                    self.db.rollback()
                    return False
                result = self.db.execute(
                    "INSERT OR IGNORE INTO program_inventory VALUES (?, ?, ?, 1, ?, ?)",
                    (
                        actor,
                        app_id,
                        revision,
                        status,
                        json.dumps(
                            {"actor": actor, "operation": operation}, sort_keys=True
                        ),
                    ),
                )
            else:
                old_version, old_status = old
                if old_version != expected_version or (old_status, status) not in {
                    ("new", "verified"),
                    ("verified", "archived"),
                }:
                    self.db.rollback()
                    return False
                receipt = json.dumps(
                    {"actor": actor, "operation": operation}, sort_keys=True
                )
                result = self.db.execute(
                    "UPDATE program_inventory SET version=version+1, status=?, receipt=? "
                    "WHERE principal=? AND app_id=? AND revision=? AND version=? AND status=?",
                    (
                        status,
                        receipt,
                        actor,
                        app_id,
                        revision,
                        expected_version,
                        old_status,
                    ),
                )
            ok = result.rowcount == 1
            if ok:
                self.db.execute(
                    "INSERT INTO inventory_receipts VALUES(?,?,?,?,?)",
                    (actor, app_id, revision, expected_version + 1, operation),
                )
                self.db.commit()
            else:
                self.db.rollback()
            return ok
        except BaseException:
            self.db.rollback()
            raise

    def read(self, session):
        actor = self.principal_for_session(session)
        if (
            type(actor) != str
            or not actor
            or self.authorize(actor, "program.read") is not True
        ):
            raise PermissionError("read denied")
        app = self.records["application"]
        row = self.db.execute(
            "SELECT version, status FROM program_inventory WHERE principal=? AND app_id=? AND revision=?",
            (actor, app["app_id"], app["revision"]),
        ).fetchone()
        return (
            {"version": 0, "status": "new"}
            if row is None
            else {"version": int(row[0]), "status": row[1]}
        )
