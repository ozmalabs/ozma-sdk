# SPDX-License-Identifier: MIT
"""Bounded, authorized multi-generation history for widget documents.

History is stored in a ``widget_history`` table on the owning
:class:`~ozma_sdk.widget_archive.DocumentStore` database.  Each commit
appends one reversible :mod:`ozma_sdk.delta_difference` delta together
with the canonical digests of its before/after models, and the document
itself is advanced with ``DocumentStore._save_locked`` inside the same
``BEGIN IMMEDIATE`` transaction.  A past version is therefore
reconstructed by replaying and digest-checking the delta chain, not by
trusting a stored snapshot.

Merges are three-way over a verified common base.  Unlike
:mod:`ozma_sdk.widget_merge`, which requires each branch to be the
immediate successor of the base, a history merge accepts branches that
have each made several commits after ``base_version``.  Both branches'
histories are replayed to their current models and the base digests
must agree before :func:`ozma_sdk.widget_merge._merge` runs.  A merge
with conflicts writes nothing: both branches are preserved exactly as
they were.
"""

import hashlib
import json
from copy import deepcopy

from .delta_difference import apply_difference, difference
from .widget_archive import MAX_BYTES, _text
from .widget_merge import _merge
from .widget_models import validate_model

MAX_HISTORY_PER_DOCUMENT = 50
MAX_HISTORY_BYTES = MAX_BYTES


def _digest(value):
    """Canonical SHA-256 digest, matching ``widget_merge.digest`` for models."""
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def _require_int(name, value, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _edits_body(edits):
    return json.dumps(
        edits,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _verify_reversible(previous, edits, result):
    """Prove ``edits`` reproduce ``result`` and invert back to ``previous``."""
    if validate_model(apply_difference(previous, edits)) != result:
        raise ValueError("history delta does not reproduce result model")
    inverse = [
        {"path": list(edit["path"]), "before": edit["after"], "after": edit["before"]}
        for edit in edits
    ]
    if apply_difference(result, inverse) != previous:
        raise ValueError("history delta is not reversible")


class History:
    """Append-only, bounded history over one :class:`DocumentStore`."""

    def __init__(self, store, *, rolling=False):
        self.rolling = rolling is True
        if not hasattr(store, "db") or not hasattr(store, "load"):
            raise TypeError("DocumentStore required")
        self.store = store
        store.db.execute(
            "CREATE TABLE IF NOT EXISTS history_floor(document_id TEXT PRIMARY KEY,version INTEGER NOT NULL)"
        )
        store.db.execute(
            "CREATE TABLE IF NOT EXISTS widget_history"
            "(document_id TEXT NOT NULL, version INTEGER NOT NULL,"
            " base_digest TEXT NOT NULL, result_digest TEXT NOT NULL,"
            " edits TEXT NOT NULL, PRIMARY KEY(document_id, version))"
        )

    def _check_bounds(self, document_id, edits_body):
        count, total = self.store.db.execute(
            "SELECT count(*), coalesce(sum(length(cast(edits as blob))), 0)"
            " FROM widget_history WHERE document_id=?",
            (document_id,),
        ).fetchone()
        if (
            self.rolling
            and count
            and (
                count >= MAX_HISTORY_PER_DOCUMENT
                or total + len(edits_body.encode()) > MAX_HISTORY_BYTES
            )
        ):
            db = self.store.db
            tip = self.store.load(document_id)
            floor = (
                max(1, tip["version"] - MAX_HISTORY_PER_DOCUMENT // 2)
                if count >= MAX_HISTORY_PER_DOCUMENT
                else tip["version"]
            )
            snapshot = self.revision(document_id, floor)["model"]
            anchor = difference({}, snapshot)
            _verify_reversible({}, anchor, snapshot)
            db.execute(
                "DELETE FROM widget_history WHERE document_id=? AND version<?",
                (document_id, floor),
            )
            db.execute(
                "UPDATE widget_history SET base_digest=?,edits=? WHERE document_id=? AND version=?",
                (_digest({}), _edits_body(anchor), document_id, floor),
            )
            db.execute(
                "INSERT OR REPLACE INTO history_floor VALUES(?,?)", (document_id, floor)
            )
            return History(self.store)._check_bounds(document_id, edits_body)
        if count >= MAX_HISTORY_PER_DOCUMENT:
            raise ValueError("history bound exceeded for document")
        if total + len(edits_body.encode()) > MAX_HISTORY_BYTES:
            raise ValueError("history byte bound exceeded for document")

    def _save_locked(self, ident, model, version):
        """Append an already authorized owner write within its existing transaction."""
        db = self.store.db
        if not db.in_transaction:
            raise RuntimeError("transaction required")
        previous = {}
        if version:
            base = self.revision(ident, version)
            if self.store.load(ident) != base:
                raise ValueError("stale history")
            previous = base["model"]
        model = validate_model(model)
        edits = difference(previous, model)
        _verify_reversible(previous, edits, model)
        body = _edits_body(edits)
        self._check_bounds(ident, body)
        db.execute(
            "INSERT INTO widget_history VALUES(?,?,?,?,?)",
            (ident, version + 1, _digest(previous), _digest(model), body),
        )
        return self.store._save_locked(ident, model, version)

    def commit(self, document_id, model, expected_version, authorize):
        """Atomically append ``model`` as the next version of ``document_id``.

        ``authorize(principal, app_id, document_id, request)`` must return
        exactly ``True`` for the request carrying the base/result digests
        and the reversible delta.  The history row and the document save
        commit together or not at all; a stale ``expected_version``, a
        non-increasing model revision, an authorization denial, or an
        exceeded history bound leaves the store unchanged.
        """
        if not callable(authorize):
            raise PermissionError("explicit history authorization required")
        ident = _text(document_id, "document id")
        _require_int("expected_version", expected_version, 0)
        new_model = validate_model(model)
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            current = self.store.load(ident)
            actual = current["version"] if current else 0
            if actual != expected_version:
                raise ValueError("stale document version")
            if expected_version == 0:
                if (
                    current is not None
                    or db.execute(
                        "SELECT 1 FROM widget_history WHERE document_id=? LIMIT 1",
                        (ident,),
                    ).fetchone()
                ):
                    raise ValueError("document already has history")
                previous = {}
            else:
                if not current:
                    raise ValueError("stale document version")
                if new_model["revision"] <= current["model"]["revision"]:
                    raise ValueError("stale model revision")
                tip = db.execute(
                    "SELECT result_digest FROM widget_history"
                    " WHERE document_id=? AND version=?",
                    (ident, expected_version),
                ).fetchone()
                if tip is None or tip[0] != _digest(current["model"]):
                    raise ValueError("history chain does not match current document")
                if self.revision(ident, expected_version) != current:
                    raise ValueError("history chain does not match current document")
                previous = current["model"]
            edits = difference(previous, new_model)
            _verify_reversible(previous, edits, new_model)
            body = _edits_body(edits)
            self._check_bounds(ident, body)
            request = {
                "operation": "widget-history-commit",
                "document": ident,
                "base_version": expected_version,
                "version": expected_version + 1,
                "base_digest": _digest(previous),
                "result_digest": _digest(new_model),
                "delta": deepcopy(edits),
                "model": deepcopy(new_model),
            }
            if (
                authorize(self.store.principal, self.store.app_id, ident, request)
                is not True
            ):
                raise PermissionError("history commit not authorized")
            db.execute(
                "INSERT INTO widget_history VALUES(?,?,?,?,?)",
                (
                    ident,
                    expected_version + 1,
                    _digest(previous),
                    _digest(new_model),
                    body,
                ),
            )
            new_version = self.store._save_locked(ident, new_model, expected_version)
            db.commit()
            return new_version
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise

    def revision(self, document_id, version):
        """Reconstruct ``{"version": version, "model": ...}`` from the delta chain.

        Every entry up to ``version`` must be present, contiguous, and
        digest-consistent; a gap, tampered edit, or digest mismatch raises
        ``ValueError`` rather than returning a guessed model.
        """
        ident = _text(document_id, "document id")
        _require_int("version", version, 1)
        floor = (
            self.store.db.execute(
                "SELECT version FROM history_floor WHERE document_id=?", (ident,)
            ).fetchone()
            or (1,)
        )[0]
        if version < floor or version - floor >= MAX_HISTORY_PER_DOCUMENT:
            raise ValueError("history version exceeds bound")
        rows = self.store.db.execute(
            "SELECT version, base_digest, result_digest, edits FROM widget_history"
            " WHERE document_id=? AND version<=? ORDER BY version",
            (ident, version),
        ).fetchall()
        if [row[0] for row in rows] != list(range(floor, version + 1)):
            raise ValueError("history chain is incomplete for document")
        current = {}
        for _row_version, base_digest, result_digest, body in rows:
            if _digest(current) != base_digest:
                raise ValueError("history digest mismatch")
            try:
                edits = json.loads(body)
            except ValueError as error:
                raise ValueError("invalid history delta") from error
            if type(edits) is not list:
                raise ValueError("invalid history delta")
            current = validate_model(apply_difference(current, edits))
            if _digest(current) != result_digest:
                raise ValueError("history digest mismatch")
        return {"version": version, "model": current}

    def merge(self, document_id, peer, base_version, expected_version, authorize):
        """Merge ``peer``'s branch into this store from a common base.

        Both stores must share the same principal/app scope and both
        histories must reconstruct the same model at ``base_version``.
        Each branch may have advanced by any number of commits.  On
        success the merged model is authorized (exactly ``True``), then
        appended as one reversible history entry on this store only.

        Returns a dict with ``version``, ``model``, ``conflicts`` and
        ``merged``.  When conflicts exist, ``merged`` is ``False``, the
        version is unchanged, authorization is not requested, and neither
        store is modified.
        """
        if not callable(authorize):
            raise PermissionError("explicit merge authorization required")
        ident = _text(document_id, "document id")
        _require_int("base_version", base_version, 1)
        _require_int("expected_version", expected_version, 1)
        if expected_version < base_version:
            raise ValueError("expected_version precedes common base")
        if isinstance(peer, History):
            peer_store = peer.store
        elif hasattr(peer, "db") and hasattr(peer, "load"):
            peer_store = peer
        else:
            raise TypeError("peer must be a DocumentStore or History")
        if (self.store.principal, self.store.app_id) != (
            peer_store.principal,
            peer_store.app_id,
        ):
            raise ValueError("store scope mismatch")
        if self.store.path.samefile(peer_store.path):
            raise ValueError("distinct stores required")
        peer_history = History(peer_store)
        base_left = self.revision(ident, base_version)
        base_right = peer_history.revision(ident, base_version)
        if base_left["model"] != base_right["model"] or _digest(
            base_left["model"]
        ) != _digest(base_right["model"]):
            raise ValueError("common base mismatch")
        left = self.store.load(ident)
        right = peer_store.load(ident)
        if not left or not right:
            raise ValueError("merge branch is missing the document")
        if left["version"] != expected_version:
            raise ValueError("stale document version")
        if right["version"] < base_version:
            raise ValueError("peer branch precedes common base")
        if left["version"] == base_version and right["version"] == base_version:
            raise ValueError("branches do not diverge from common base")
        if self.revision(ident, expected_version)["model"] != left["model"]:
            raise ValueError("history chain does not match current document")
        if peer_history.revision(ident, right["version"])["model"] != right["model"]:
            raise ValueError("peer history chain does not match current document")
        merged, conflicts = _merge(base_left["model"], left["model"], right["model"])
        if merged is None or conflicts:
            return {
                "document": ident,
                "base_version": base_version,
                "left_version": left["version"],
                "right_version": right["version"],
                "expected_version": expected_version,
                "version": expected_version,
                "model": merged,
                "conflicts": list(conflicts),
                "merged": False,
            }
        db = self.store.db
        db.execute("BEGIN IMMEDIATE")
        try:
            current_left = self.store.load(ident)
            current_right = peer_store.load(ident)
            if (
                not current_left
                or current_left["version"] != expected_version
                or current_left["model"] != left["model"]
            ):
                raise ValueError("stale document version")
            if (
                not current_right
                or current_right["version"] != right["version"]
                or current_right["model"] != right["model"]
            ):
                raise ValueError("stale peer version")
            tip = db.execute(
                "SELECT result_digest FROM widget_history"
                " WHERE document_id=? AND version=?",
                (ident, expected_version),
            ).fetchone()
            if tip is None or tip[0] != _digest(left["model"]):
                raise ValueError("history chain does not match current document")
            edits = difference(left["model"], merged)
            _verify_reversible(left["model"], edits, merged)
            body = _edits_body(edits)
            self._check_bounds(ident, body)
            request = {
                "operation": "widget-history-merge",
                "document": ident,
                "base_version": base_version,
                "base_digest": _digest(base_left["model"]),
                "left_version": expected_version,
                "right_version": right["version"],
                "expected_version": expected_version,
                "version": expected_version + 1,
                "result_digest": _digest(merged),
                "delta": deepcopy(edits),
                "model": deepcopy(merged),
            }
            if (
                authorize(self.store.principal, self.store.app_id, ident, request)
                is not True
            ):
                raise PermissionError("history merge not authorized")
            if peer_store.load(ident) != right:
                raise ValueError("stale peer version")
            db.execute(
                "INSERT INTO widget_history VALUES(?,?,?,?,?)",
                (
                    ident,
                    expected_version + 1,
                    _digest(left["model"]),
                    _digest(merged),
                    body,
                ),
            )
            new_version = self.store._save_locked(ident, merged, expected_version)
            db.commit()
            return {
                "document": ident,
                "base_version": base_version,
                "left_version": expected_version,
                "right_version": right["version"],
                "expected_version": expected_version,
                "version": new_version,
                "model": validate_model(merged),
                "conflicts": [],
                "merged": True,
            }
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
