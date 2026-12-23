"""Owner-side, append-only decision receipts scoped to a private document store."""

import hashlib
import json

from .widget_archive import _text


class ReviewOwner:
    """The host supplies a trusted session resolver and a fresh policy check."""

    def __init__(self, store, principal_for_session, authorize, *, history=None):
        if history is not None and history.store is not store:
            raise ValueError("wrong history owner")
        self.writer = store if history is None else history
        self.store = store
        self.identity = principal_for_session
        self.authorize = authorize
        store.db.execute("""CREATE TABLE IF NOT EXISTS document_review_events(
            document TEXT, seq INTEGER, request TEXT UNIQUE, actor TEXT, operation TEXT,
            subject INTEGER, version INTEGER, value TEXT, digest TEXT,
            PRIMARY KEY(document,seq))""")

    def _check(self, session, key, operation, subject):
        actor = _text(self.identity(session), "authenticated principal")
        if (
            self.authorize(
                actor, self.store.principal, self.store.app_id, key, operation, subject
            )
            is not True
        ):
            raise PermissionError("review access denied")
        return actor

    def events(self, session, key, after=0):
        self._check(session, key, "read", None)
        if type(after) != int or after < 0:
            raise ValueError("invalid cursor")
        return [
            {
                "seq": seq,
                "actor": actor,
                "operation": op,
                "subject": subject,
                "version": version,
                "text": value,
            }
            for seq, actor, op, subject, version, value in self.store.db.execute(
                "SELECT seq,actor,operation,subject,version,value FROM document_review_events WHERE document=? AND seq>? ORDER BY seq LIMIT 100",
                (key, after),
            )
        ]

    def submit(
        self, session, key, *, request, version, operation, text="", subject=None
    ):
        _text(key, "document")
        _text(request, "request")
        if (
            type(version) != int
            or version < 1
            or operation
            not in ("comment", "reply", "resolve", "suggest", "accept", "reject")
        ):
            raise ValueError("invalid request")
        if (operation in ("comment", "suggest") and subject is not None) or (
            operation not in ("comment", "suggest")
            and (type(subject) != int or subject < 1)
        ):
            raise ValueError("invalid thread")
        if (
            type(text) != str
            or len(text.encode()) > 8192
            or "\0" in text
            or (operation in ("resolve", "accept", "reject") and text)
            or (operation not in ("resolve", "accept", "reject") and not text.strip())
        ):
            raise ValueError("invalid text")
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            actor = self._check(session, key, operation, subject)
            digest = hashlib.sha256(
                json.dumps([key, actor, version, operation, subject, text]).encode()
            ).hexdigest()
            prior = db.execute(
                "SELECT seq,digest FROM document_review_events WHERE request=?",
                (request,),
            ).fetchone()
            if prior:
                if prior[1] != digest:
                    raise ValueError("request identity conflict")
                db.rollback()
                return prior[0]
            current = self.store.load(key)
            if not current or current["version"] != version:
                raise ValueError("stale document")
            if operation in ("suggest", "accept", "reject"):
                from .widget_edit import propose_edit

                if operation == "suggest":
                    proposal = json.loads(text)
                    if (
                        not isinstance(proposal, dict)
                        or proposal.get("op") != "replace_run"
                    ):
                        raise ValueError("expected run replacement")
                    propose_edit(current["model"], proposal, lambda _: True)
                else:
                    pending = db.execute(
                        "SELECT version,value FROM document_review_events WHERE document=? AND seq=? AND operation='suggest'",
                        (key, subject),
                    ).fetchone()
                    if (
                        not pending
                        or pending[0] != version
                        or db.execute(
                            "SELECT 1 FROM document_review_events WHERE document=? AND subject=? AND operation IN ('accept','reject')",
                            (key, subject),
                        ).fetchone()
                    ):
                        raise ValueError("stale or closed suggestion")
                    if operation == "accept":
                        model = propose_edit(
                            current["model"],
                            json.loads(pending[1]),
                            lambda _: (
                                self._check(session, key, "write", subject) == actor
                            ),
                        )
                        self.writer._save_locked(key, model, version)
            elif subject is not None:
                if (
                    not db.execute(
                        "SELECT 1 FROM document_review_events WHERE document=? AND seq=? AND operation='comment'",
                        (key, subject),
                    ).fetchone()
                    or db.execute(
                        "SELECT 1 FROM document_review_events WHERE document=? AND subject=? AND operation='resolve'",
                        (key, subject),
                    ).fetchone()
                ):
                    raise ValueError("unknown or closed thread")
            seq = db.execute(
                "SELECT coalesce(max(seq),0)+1 FROM document_review_events WHERE document=?",
                (key,),
            ).fetchone()[0]
            if seq > 1024:
                raise ValueError("review event limit")
            db.execute(
                "INSERT INTO document_review_events VALUES(?,?,?,?,?,?,?,?,?)",
                (key, seq, request, actor, operation, subject, version, text, digest),
            )
            db.commit()
            return seq
        except BaseException:
            db.rollback()
            raise
