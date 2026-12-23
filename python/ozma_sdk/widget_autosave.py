"""Cooperative, version-bound autosaving for widget document edits."""

import json
import time
import uuid

from .delivery_intent import DEFAULT_SAVE, validate_save
from .delta_difference import difference
from .widget_archive import MAX_BYTES
from .widget_edit import propose_edit
from .widget_models import validate_model


class WidgetAutosave:
    """Autosave authorized proposals after idle/max-wait, with private recovery.

    Call :meth:`tick` from the owning event loop. ``authorize`` is invoked both
    when proposing an edit and immediately before persistence.
    """

    def __init__(
        self,
        store,
        document_id,
        authorize,
        *,
        policy=DEFAULT_SAVE,
        clock=time.monotonic,
        history=None,
    ):
        validate_save(policy)
        if not callable(authorize) or not callable(clock):
            raise TypeError("authorize and clock must be callable")
        self.store = store
        if history is not None and history.store is not store:
            raise ValueError("wrong history owner")
        self.writer = store if history is None else history
        self.document_id = document_id
        self.authorize = authorize
        self.clock = clock
        self.policy = json.loads(json.dumps(policy))
        self.idle = policy["trigger"]["afterIdleMs"] / 1000
        self.max_wait = policy["trigger"]["maxWaitMs"] / 1000
        self._ensure_table()
        self._token = self._draft = None
        self._base = None
        self._first = self._last = None
        self._conflict = None
        self._recover()

    def _ensure_table(self):
        self.store.db.execute(
            "CREATE TABLE IF NOT EXISTS widget_conflicts(document_id TEXT PRIMARY KEY,base_version INTEGER NOT NULL,body TEXT NOT NULL)"
        )
        self.store.db.execute(
            "CREATE TABLE IF NOT EXISTS widget_autosave (document_id TEXT PRIMARY KEY, token TEXT NOT NULL, base_version INTEGER NOT NULL, body TEXT NOT NULL)"
        )

    def _recover(self):
        conflict = self.store.db.execute(
            "SELECT body FROM widget_conflicts WHERE document_id=?", (self.document_id,)
        ).fetchone()
        if conflict:
            self._conflict = validate_model(json.loads(conflict[0]))
        row = self.store.db.execute(
            "SELECT token,base_version,body FROM widget_autosave WHERE document_id=?",
            (self.document_id,),
        ).fetchone()
        if row:
            self._token, self._base, body = row
            self._draft = validate_model(json.loads(body))
            self._first = self._last = self.clock()

    @property
    def draft(self):
        return None if self._draft is None else validate_model(self._draft)

    @property
    def conflict(self):
        return None if self._conflict is None else validate_model(self._conflict)

    def propose(self, proposal):
        if self._conflict is not None:
            raise ValueError("resolve saved conflict first")
        current = self.store.load(self.document_id)
        if self._draft is None:
            if current is None:
                raise ValueError("document does not exist")
            self._base = current["version"]
            model = current["model"]
        else:
            model = self._draft
        result = propose_edit(
            model,
            proposal,
            lambda req: self.authorize(
                self.store.principal, self.store.app_id, self.document_id, req
            ),
        )
        now = self.clock()
        token = uuid.uuid4().hex
        body = json.dumps(
            result, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            existing = db.execute(
                "SELECT token FROM widget_autosave WHERE document_id=?",
                (self.document_id,),
            ).fetchone()
            if (existing[0] if existing else None) != self._token or db.execute(
                "SELECT 1 FROM widget_conflicts WHERE document_id=?",
                (self.document_id,),
            ).fetchone():
                raise ValueError("stale draft")
            if self.store.load(self.document_id)["version"] != self._base:
                raise ValueError("stale document")
            size = db.execute(
                "SELECT coalesce(sum(length(cast(body as blob))),0) FROM widget_autosave WHERE document_id!=?",
                (self.document_id,),
            ).fetchone()[0]
            if size + len(body.encode()) > MAX_BYTES:
                raise ValueError("draft budget exceeded")
            db.execute(
                "INSERT OR REPLACE INTO widget_autosave VALUES(?,?,?,?)",
                (self.document_id, token, self._base, body),
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        if self._draft is None:
            self._first = now
        self._token = token
        self._last = now
        self._draft = result
        return self.draft

    def tick(self):
        if self._draft is None:
            return False
        now = self.clock()
        if now - self._last >= self.idle or now - self._first >= self.max_wait:
            self.flush()
            return True
        return False

    def event(self, name):
        return self.flush() if name in self.policy["flushOn"] else False

    def flush(self):
        if self._draft is None:
            return False
        draft, base, token = self._draft, self._base, self._token
        # Reauthorize against the current version immediately before saving.
        current = self.store.load(self.document_id)
        if current and current["version"] == base:
            request = {
                "revision": current["model"]["revision"],
                "op": "autosave",
                "baseVersion": base,
                "delta": difference(current["model"], draft),
            }
            if (
                self.authorize(
                    self.store.principal, self.store.app_id, self.document_id, request
                )
                is not True
            ):
                raise PermissionError("save not authorized")
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            if (
                db.execute(
                    "DELETE FROM widget_autosave WHERE document_id=? AND token=?",
                    (self.document_id, token),
                ).rowcount
                != 1
            ):
                raise ValueError("stale draft")
            latest = self.store.load(self.document_id)
            if latest != current or not current or current["version"] != base:
                db.execute(
                    "INSERT INTO widget_conflicts VALUES(?,?,?)",
                    (self.document_id, base, json.dumps(draft, ensure_ascii=False)),
                )
                version = None
            else:
                version = self.writer._save_locked(self.document_id, draft, base)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        self._reset()
        if version is None:
            self._conflict = validate_model(draft)
            raise ValueError("stale document version; draft preserved as conflict")
        return version

    def resolve(self, expected_version, model):
        """Commit a reviewed merge and clear only the matching conflict."""
        if self._conflict is None:
            raise ValueError("no conflict")
        current = self.store.load(self.document_id)
        merged = validate_model(model)
        if current["version"] != expected_version:
            raise ValueError("stale document")
        request = {
            "op": "resolve",
            "baseVersion": expected_version,
            "delta": difference(current["model"], merged),
        }
        if (
            self.authorize(
                self.store.principal, self.store.app_id, self.document_id, request
            )
            is not True
        ):
            raise PermissionError("merge not authorized")
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            if (
                db.execute(
                    "DELETE FROM widget_conflicts WHERE document_id=? AND body=?",
                    (self.document_id, json.dumps(self._conflict, ensure_ascii=False)),
                ).rowcount
                != 1
            ):
                raise ValueError("stale conflict")
            version = self.writer._save_locked(
                self.document_id, merged, expected_version
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        self._conflict = None
        return version

    def _reset(self):
        self._draft = self._base = self._first = self._last = None
        self._token = None
