"""Bounded, explicit three-way merge for disconnected widget stores.

Only table cells and document runs are mergeable. Structural edits are kept as
conflicts rather than guessed at. A preview is inert; apply reauthorizes and
uses DocumentStore's transactional save checks as the race guard.
"""

import hashlib
import json
from copy import deepcopy

from .widget_models import validate_model

MAX_DOCUMENTS = 128


def _body(model):
    return json.dumps(
        model,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(model):
    """Canonical SHA-256 digest of a validated model."""
    return hashlib.sha256(_body(validate_model(model)).encode()).hexdigest()


def _slots(base, branch):
    if base["type"] != branch["type"]:
        return None
    if base["type"] == "table":
        if base["columns"] != branch["columns"] or len(base["rows"]) != len(
            branch["rows"]
        ):
            return None
        return {
            ("cell", r, c): branch["rows"][r][c]
            for r in range(len(base["rows"]))
            for c in range(len(base["columns"]))
        }
    if base["type"] == "document":
        if [len(p) for p in base["paragraphs"]] != [
            len(p) for p in branch["paragraphs"]
        ]:
            return None
        return {
            ("run", p, r): branch["paragraphs"][p][r]
            for p in range(len(base["paragraphs"]))
            for r in range(len(base["paragraphs"][p]))
        }
    return None


def _merge(base, left, right):
    if left["type"] != right["type"] or left["type"] not in ("table", "document"):
        return None, ["structure"]
    ls, rs = _slots(base, left), _slots(base, right)
    if ls is None or rs is None:
        return None, ["structure"]
    out = json.loads(_body(base))
    conflicts = []
    for address in ls:
        original = (
            base["rows"][address[1]][address[2]]
            if address[0] == "cell"
            else base["paragraphs"][address[1]][address[2]]
        )
        a, b = ls[address], rs[address]
        if a != original and b != original and a != b:
            conflicts.append(address)
            continue
        value = b if a == original else a
        if address[0] == "cell":
            out["rows"][address[1]][address[2]] = value
        else:
            out["paragraphs"][address[1]][address[2]] = value
    out["revision"] = max(left["revision"], right["revision"], base["revision"]) + 1
    return validate_model(out), conflicts


def preview(
    base,
    left_store,
    right_store,
    document_ids,
    *,
    base_versions,
    left_versions,
    right_versions,
):
    """Create an inert, bounded merge preview from two disconnected stores.

    ``base`` is an explicit map of IDs to ``{"version", "model"}`` snapshots.
    Both branches must be the immediate successor, and each stored predecessor
    hash must match the canonical common-base digest.
    """
    if type(document_ids) not in (list, tuple) or len(document_ids) > MAX_DOCUMENTS:
        raise ValueError("bounded document id list required")
    ids = list(document_ids)
    if (
        len(set(ids)) != len(ids)
        or set(base_versions) != set(ids)
        or set(left_versions) != set(ids)
        or set(right_versions) != set(ids)
    ):
        raise ValueError("exact version maps required")
    if type(base) is not dict or set(base) != set(ids):
        raise ValueError("explicit common base required")
    if (left_store.principal, left_store.app_id) != (
        right_store.principal,
        right_store.app_id,
    ):
        raise ValueError("store scope mismatch")
    results = {}
    for ident in ids:
        snap = base[ident]
        if type(snap) is not dict or set(snap) != {"version", "model"}:
            raise ValueError("invalid common base")
        if type(snap["version"]) is not int or snap["version"] < 1:
            raise ValueError("invalid base version")
        if base_versions[ident] != snap["version"]:
            raise ValueError("unexpected base version")
        bm = validate_model(snap["model"])
        left, right = left_store.load(ident), right_store.load(ident)
        if (
            not left
            or not right
            or left["version"] != left_versions[ident]
            or right["version"] != right_versions[ident]
        ):
            raise ValueError("stale branch version")
        if (
            left_versions[ident] != snap["version"] + 1
            or right_versions[ident] != snap["version"] + 1
        ):
            raise ValueError("branches must directly follow common base")
        expected = digest(bm)
        for store in (left_store, right_store):
            row = store.db.execute(
                "SELECT predecessor FROM documents WHERE id=?", (ident,)
            ).fetchone()
            if row is None or row[0] != expected:
                raise ValueError("common base digest does not match branch predecessor")
        merged, conflicts = _merge(bm, left["model"], right["model"])
        results[ident] = {
            "base_version": snap["version"],
            "base_digest": expected,
            "left_version": left["version"],
            "right_version": right["version"],
            "model": merged,
            "conflicts": conflicts,
        }
    return {
        "store": left_store,
        "peer": right_store,
        "base": deepcopy(base),
        "versions": dict(left_versions),
        "documents": results,
    }


def apply(preview_result, authorize):
    """Reauthorize and atomically save a conflict-free preview to left_store."""
    if not callable(authorize):
        raise PermissionError("explicit merge authorization required")
    store, peer = preview_result["store"], preview_result["peer"]
    versions = dict(preview_result["versions"])

    def refresh():
        return preview(
            preview_result["base"],
            store,
            peer,
            list(versions),
            base_versions={k: v - 1 for k, v in versions.items()},
            left_versions=versions,
            right_versions=versions,
        )["documents"]

    docs = refresh()
    if docs != preview_result["documents"]:
        raise ValueError("stale merge preview")
    for ident, entry in docs.items():
        if entry["conflicts"]:
            raise ValueError("merge conflicts must be resolved before apply: " + ident)
        request = {
            "operation": "widget-merge",
            "document": ident,
            "base_digest": entry["base_digest"],
            "version": entry["left_version"],
            "model": deepcopy(entry["model"]),
            "digest": digest(entry["model"]),
        }
        if authorize(store.principal, store.app_id, ident, request) is not True:
            raise PermissionError("merge authorization denied")
    store.db.execute("BEGIN IMMEDIATE")
    try:
        if refresh() != docs:
            raise ValueError("stale merge preview")
        for ident, entry in docs.items():
            store._save_locked(ident, entry["model"], versions[ident])
        store.db.commit()
    except BaseException:
        store.db.rollback()
        raise
    return {ident: version + 1 for ident, version in versions.items()}
