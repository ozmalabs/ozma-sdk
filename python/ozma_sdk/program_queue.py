"""Bounded, principal-scoped durable queue for program transition requests."""

import json

from .widget_intent import validate_records, identifier


def _encoded(value):
    try:
        body = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if json.loads(body) != value:
            raise ValueError
        return body
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("value must be JSON-compatible") from exc


class PendingQueue:
    """SQLite queue. Sessions are used only to resolve and authorize a principal."""

    def __init__(
        self,
        db,
        principal_for_session,
        authorize,
        *,
        max_entries=1024,
        max_entry_bytes=65536,
    ):
        if (
            type(max_entries) is not int
            or max_entries < 1
            or type(max_entry_bytes) is not int
            or max_entry_bytes < 1
        ):
            raise ValueError("invalid queue bounds")
        self.db = db
        self.identity = principal_for_session
        self.authorize = authorize
        self.max_entries = max_entries
        self.max_entry_bytes = max_entry_bytes
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_pending (id INTEGER PRIMARY KEY AUTOINCREMENT, principal TEXT NOT NULL, records TEXT NOT NULL, request TEXT NOT NULL, item TEXT NOT NULL, expected_version INTEGER NOT NULL, request_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', UNIQUE(principal, request_id))"
        )

    def _principal(self, session, action):
        actor = self.identity(session)
        if (
            type(actor) is not str
            or not actor.strip()
            or len(actor) > 256
            or self.authorize(actor, action) is not True
        ):
            raise PermissionError("denied")
        return actor

    def enqueue(self, session, records, request, *, item, expected_version, request_id):
        actor = self._principal(session, "enqueue")
        records = validate_records(records)
        identifier(item)
        if (
            type(expected_version) is not int
            or not 0 <= expected_version < 2**63
            or type(request) is not dict
            or type(request_id) is not str
            or not request_id
            or len(request_id) > 128
        ):
            raise ValueError("invalid queued transition")
        app = records["application"]
        key = request.get("control")
        if type(key) is not str or key not in app["transitions"]["transitions"]:
            raise ValueError("request is not a program transition")
        task = app["tasks"].get("invoke." + key)
        admitted = dict(
            appId=app["app_id"],
            revision=app["revision"],
            control=key,
            target="invoke." + key,
            task=task,
            arguments={},
        )
        if task is None or _encoded(request) != _encoded(admitted):
            raise ValueError("unadmitted transition request")
        encoded_records, encoded_request = _encoded(records), _encoded(request)
        if (
            len(encoded_records.encode()) + len(encoded_request.encode())
            > self.max_entry_bytes
        ):
            raise ValueError("queue entry too large")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute(
                "SELECT records,request,item,expected_version FROM program_pending WHERE principal=? AND request_id=?",
                (actor, request_id),
            ).fetchone()
            signature = (encoded_records, encoded_request, item, expected_version)
            if old is not None:
                if old != signature:
                    raise ValueError("request id already used for different work")
                self.db.commit()
                return
            count = self.db.execute(
                "SELECT count(*) FROM program_pending WHERE principal=?", (actor,)
            ).fetchone()[0]
            if count >= self.max_entries:
                raise OverflowError("queue full")
            self.db.execute(
                "INSERT INTO program_pending(principal,records,request,item,expected_version,request_id) VALUES(?,?,?,?,?,?)",
                (
                    actor,
                    encoded_records,
                    encoded_request,
                    item,
                    expected_version,
                    request_id,
                ),
            )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def replay_one(self, session, deliver):
        if self.db.in_transaction:
            raise ValueError("independent queue transaction required")
        actor = self._principal(session, "replay")
        row = self.db.execute(
            "SELECT id,records,request,item,expected_version,request_id FROM program_pending WHERE principal=? AND status='pending' ORDER BY id LIMIT 1",
            (actor,),
        ).fetchone()
        if row is None:
            return None
        ident, records, request, item, version, request_id = row
        accepted = deliver(
            validate_records(json.loads(records)),
            json.loads(request),
            item,
            version,
            request_id,
        )
        if type(accepted) != bool:
            raise ValueError("invalid delivery result")
        with self.db:
            if accepted:
                self.db.execute(
                    "DELETE FROM program_pending WHERE id=? AND principal=?",
                    (ident, actor),
                )
            else:
                self.db.execute(
                    "UPDATE program_pending SET status='conflict' WHERE id=? AND principal=?",
                    (ident, actor),
                )
        return accepted

    def conflicts(self, session):
        actor = self._principal(session, "inspect")
        return [
            dict(
                request_id=key,
                item=item,
                expected_version=version,
                request=json.loads(request),
            )
            for key, item, version, request in self.db.execute(
                "SELECT request_id,item,expected_version,request FROM program_pending WHERE principal=? AND status='conflict' ORDER BY id LIMIT 64",
                (actor,),
            )
        ]

    def acknowledge(self, session, request_id):
        actor = self._principal(session, "acknowledge")
        if self.db.in_transaction:
            raise ValueError("independent transaction required")
        with self.db:
            return (
                self.db.execute(
                    "DELETE FROM program_pending WHERE principal=? AND request_id=? AND status='conflict'",
                    (actor, request_id),
                ).rowcount
                == 1
            )
