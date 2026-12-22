from copy import deepcopy

import pytest

from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_history import MAX_HISTORY_PER_DOCUMENT, History, _digest


TABLE = {
    "type": "table",
    "revision": 1,
    "columns": ["a", "b"],
    "rows": [["x", "y"], ["p", "q"]],
}
DOC = {
    "type": "document",
    "revision": 1,
    "paragraphs": [[{"text": "one"}, {"text": "two"}]],
}


def allow(*args):
    return True


def test_recheck_peer_after_policy(tmp_path):
    left, right, a, b = pair_histories(tmp_path, TABLE)
    with left, right:
        with pytest.raises(ValueError):
            a.revision("doc", 2**50)
        b.commit("doc", dict(TABLE, revision=2), 1, allow)

        def advance(*args):
            b.commit("doc", dict(TABLE, revision=3), 2, allow)
            return True

        with pytest.raises(ValueError, match="stale peer"):
            a.merge("doc", b, 1, 1, advance)
        assert left.load("doc")["version"] == 1


def recorder(calls):
    def authorize(*args):
        calls.append(args)
        return True

    return authorize


def table(revision, rows):
    return {"type": "table", "revision": revision, "columns": ["a", "b"], "rows": rows}


def pair_histories(tmp_path, model, *, principal="principal", app_id="app"):
    """Two real stores with the same base committed through History."""
    left = DocumentStore(tmp_path / "left.db", principal, app_id)
    right = DocumentStore(tmp_path / "right.db", principal, app_id)
    left_history = History(left)
    right_history = History(right)
    for history in (left_history, right_history):
        assert history.commit("doc", deepcopy(model), 0, allow) == 1
    return left, right, left_history, right_history


def test_commit_and_revision_replays_digest_checked_chain(tmp_path):
    left, right, left_history, _right_history = pair_histories(tmp_path, TABLE)
    try:
        assert (
            left_history.commit("doc", table(2, [["left", "y"], ["p", "q"]]), 1, allow)
            == 2
        )
        assert (
            left_history.commit(
                "doc", table(3, [["left", "y"], ["left2", "q"]]), 2, allow
            )
            == 3
        )
        assert left_history.revision("doc", 1) == {"version": 1, "model": TABLE}
        assert left_history.revision("doc", 2)["model"] == table(
            2, [["left", "y"], ["p", "q"]]
        )
        assert left_history.revision("doc", 3) == left.load("doc")
        with pytest.raises(ValueError):
            left_history.revision("doc", 4)
        with pytest.raises(ValueError):
            left_history.revision("doc", 0)

        # A tampered digest must be detected, not replayed silently.
        left.db.execute(
            "UPDATE widget_history SET result_digest=? WHERE document_id=? AND version=?",
            ("0" * 64, "doc", 2),
        )
        with pytest.raises(ValueError):
            left_history.revision("doc", 3)
        left.db.execute(
            "UPDATE widget_history SET result_digest=? WHERE document_id=? AND version=?",
            (_digest(table(2, [["left", "y"], ["p", "q"]])), "doc", 2),
        )
        assert left_history.revision("doc", 3)["model"]["revision"] == 3

        # A gap in the chain is incomplete history, not a guess.
        left.db.execute(
            "DELETE FROM widget_history WHERE document_id=? AND version=?", ("doc", 2)
        )
        with pytest.raises(ValueError):
            left_history.revision("doc", 3)
        assert left_history.revision("doc", 1)["model"] == TABLE
    finally:
        left.close()
        right.close()


def test_commit_authorization_and_stale_guards_are_atomic(tmp_path):
    store = DocumentStore(tmp_path / "only.db", "principal", "app")
    try:
        history = History(store)
        with pytest.raises(PermissionError):
            history.commit("doc", TABLE, 0, lambda *args: False)
        assert store.load("doc") is None
        with pytest.raises(ValueError):
            history.revision("doc", 1)
        with pytest.raises(PermissionError):
            history.commit("doc", TABLE, 0, True)

        calls = []
        assert history.commit("doc", TABLE, 0, recorder(calls)) == 1
        principal, app_id, ident, request = calls[0]
        assert (principal, app_id, ident) == ("principal", "app", "doc")
        assert request["operation"] == "widget-history-commit"
        assert request["base_version"] == 0
        assert request["version"] == 1
        assert request["result_digest"] == _digest(TABLE)
        assert request["delta"]

        # Stale expected version, stale model revision, and denial leave
        # the current version and history untouched.
        with pytest.raises(ValueError):
            history.commit("doc", table(2, [["n", "y"], ["p", "q"]]), 0, allow)
        with pytest.raises(ValueError):
            history.commit("doc", table(1, [["n", "y"], ["p", "q"]]), 1, allow)
        with pytest.raises(PermissionError):
            history.commit(
                "doc", table(2, [["n", "y"], ["p", "q"]]), 1, lambda *_: False
            )
        assert store.load("doc")["version"] == 1

        assert history.commit("doc", table(2, [["n", "y"], ["p", "q"]]), 1, allow) == 2

        # A write that bypasses History breaks the chain check on the
        # next commit instead of being adopted silently.
        store.save("doc", table(3, [["bypass", "y"], ["p", "q"]]), 2)
        with pytest.raises(ValueError):
            history.commit("doc", table(4, [["next", "y"], ["p", "q"]]), 3, allow)
        assert store.load("doc")["version"] == 3
        assert store.load("doc")["model"]["rows"][0][0] == "bypass"
    finally:
        store.close()


def test_history_bound_is_enforced(tmp_path):
    store = DocumentStore(tmp_path / "only.db", "principal", "app")
    try:
        history = History(store)
        assert history.commit("doc", TABLE, 0, allow) == 1
        for version in range(2, MAX_HISTORY_PER_DOCUMENT + 1):
            assert (
                history.commit(
                    "doc",
                    table(version, [[f"v{version}", "y"], ["p", "q"]]),
                    version - 1,
                    allow,
                )
                == version
            )
        with pytest.raises(ValueError, match="history bound"):
            history.commit(
                "doc",
                table(MAX_HISTORY_PER_DOCUMENT + 1, [["overflow", "y"], ["p", "q"]]),
                MAX_HISTORY_PER_DOCUMENT,
                allow,
            )
        assert store.load("doc")["version"] == MAX_HISTORY_PER_DOCUMENT
        assert (
            history.revision("doc", MAX_HISTORY_PER_DOCUMENT)["model"]["rows"][0][0]
            == f"v{MAX_HISTORY_PER_DOCUMENT}"
        )
    finally:
        store.close()


def test_multi_generation_disjoint_table_merge(tmp_path):
    left, right, left_history, right_history = pair_histories(tmp_path, TABLE)
    try:
        left_history.commit("doc", table(2, [["left1", "y"], ["p", "q"]]), 1, allow)
        left_history.commit("doc", table(3, [["left1", "left2"], ["p", "q"]]), 2, allow)
        right_history.commit("doc", table(2, [["x", "y"], ["right1", "q"]]), 1, allow)
        right_history.commit(
            "doc", table(3, [["x", "y"], ["right1", "right2"]]), 2, allow
        )

        calls = []
        result = left_history.merge("doc", right_history, 1, 3, recorder(calls))
        assert result["merged"] is True
        assert result["version"] == 4
        assert result["conflicts"] == []
        assert result["model"] == table(4, [["left1", "left2"], ["right1", "right2"]])
        assert left.load("doc") == {"version": 4, "model": result["model"]}
        assert right.load("doc")["version"] == 3
        assert left_history.revision("doc", 4)["model"] == result["model"]
        assert left_history.revision("doc", 3)["model"] == table(
            3, [["left1", "left2"], ["p", "q"]]
        )

        assert len(calls) == 1
        principal, app_id, ident, request = calls[0]
        assert (principal, app_id, ident) == ("principal", "app", "doc")
        assert request["operation"] == "widget-history-merge"
        assert request["base_version"] == 1
        assert request["left_version"] == 3
        assert request["right_version"] == 3
        assert request["version"] == 4
        assert request["result_digest"] == _digest(result["model"])
    finally:
        left.close()
        right.close()


def test_multi_generation_disjoint_document_merge(tmp_path):
    left, right, left_history, right_history = pair_histories(tmp_path, DOC)
    try:
        left_history.commit(
            "doc",
            {
                "type": "document",
                "revision": 2,
                "paragraphs": [[{"text": "left-one"}, {"text": "two"}]],
            },
            1,
            allow,
        )
        left_history.commit(
            "doc",
            {
                "type": "document",
                "revision": 3,
                "paragraphs": [[{"text": "left-one-final"}, {"text": "two"}]],
            },
            2,
            allow,
        )
        right_history.commit(
            "doc",
            {
                "type": "document",
                "revision": 2,
                "paragraphs": [[{"text": "one"}, {"text": "right-two"}]],
            },
            1,
            allow,
        )
        right_history.commit(
            "doc",
            {
                "type": "document",
                "revision": 3,
                "paragraphs": [[{"text": "one"}, {"text": "right-two-final"}]],
            },
            2,
            allow,
        )

        result = left_history.merge("doc", right_history, 1, 3, allow)
        assert result["merged"] is True
        assert result["version"] == 4
        assert result["model"] == {
            "type": "document",
            "revision": 4,
            "paragraphs": [
                [
                    {"text": "left-one-final", "bold": False, "italic": False},
                    {"text": "right-two-final", "bold": False, "italic": False},
                ]
            ],
        }
        assert right.load("doc")["version"] == 3
    finally:
        left.close()
        right.close()


def test_merge_accepts_peer_store(tmp_path):
    left, right, left_history, _right_history = pair_histories(tmp_path, TABLE)
    try:
        left_history.commit("doc", table(2, [["left", "y"], ["p", "q"]]), 1, allow)
        History(right).commit("doc", table(2, [["x", "right"], ["p", "q"]]), 1, allow)
        result = left_history.merge("doc", right, 1, 2, allow)
        assert result["merged"] is True
        assert result["version"] == 3
        assert result["model"]["rows"] == [["left", "right"], ["p", "q"]]
    finally:
        left.close()
        right.close()


def test_merge_conflicts_preserve_both_branches(tmp_path):
    left, right, left_history, right_history = pair_histories(tmp_path, TABLE)
    try:
        left_history.commit("doc", table(2, [["left", "y"], ["p", "q"]]), 1, allow)
        left_history.commit("doc", table(3, [["left", "left2"], ["p", "q"]]), 2, allow)
        right_history.commit("doc", table(2, [["right", "y"], ["p", "q"]]), 1, allow)
        right_history.commit(
            "doc", table(3, [["right", "y"], ["right2", "q"]]), 2, allow
        )

        calls = []
        result = left_history.merge("doc", right_history, 1, 3, recorder(calls))
        assert result["merged"] is False
        assert result["conflicts"] == [("cell", 0, 0)]
        assert result["version"] == 3
        assert calls == []
        assert left.load("doc")["version"] == 3
        assert left.load("doc")["model"]["rows"] == [["left", "left2"], ["p", "q"]]
        assert right.load("doc")["version"] == 3
        assert right.load("doc")["model"]["rows"] == [["right", "y"], ["right2", "q"]]
        with pytest.raises(ValueError):
            left_history.revision("doc", 4)
    finally:
        left.close()
        right.close()


def test_merge_structural_conflict_and_stale_expected_version(tmp_path):
    left, right, left_history, right_history = pair_histories(tmp_path, TABLE)
    try:
        left_history.commit(
            "doc",
            {
                "type": "table",
                "revision": 2,
                "columns": ["a", "b", "c"],
                "rows": [["x", "y", "new"], ["p", "q", "new"]],
            },
            1,
            allow,
        )
        right_history.commit("doc", table(2, [["right", "y"], ["p", "q"]]), 1, allow)

        calls = []
        result = left_history.merge("doc", right_history, 1, 2, recorder(calls))
        assert result["merged"] is False
        assert result["model"] is None
        assert result["conflicts"] == ["structure"]
        assert calls == []
        assert left.load("doc")["version"] == 2
        assert right.load("doc")["version"] == 2

        with pytest.raises(ValueError):
            left_history.merge("doc", right_history, 1, 1, allow)
    finally:
        left.close()
        right.close()


def test_merge_denial_is_atomic(tmp_path):
    left, right, left_history, right_history = pair_histories(tmp_path, TABLE)
    try:
        left_history.commit("doc", table(2, [["left", "y"], ["p", "q"]]), 1, allow)
        right_history.commit("doc", table(2, [["x", "right"], ["p", "q"]]), 1, allow)

        with pytest.raises(PermissionError):
            left_history.merge("doc", right_history, 1, 2, True)
        with pytest.raises(PermissionError):
            left_history.merge("doc", right_history, 1, 2, lambda *_: False)
        assert left.load("doc")["version"] == 2
        assert right.load("doc")["version"] == 2
        with pytest.raises(ValueError):
            left_history.revision("doc", 3)
    finally:
        left.close()
        right.close()


def test_merge_rejects_scope_and_common_base_mismatch(tmp_path):
    left = DocumentStore(tmp_path / "left.db", "principal", "app")
    right = DocumentStore(tmp_path / "right.db", "other", "app")
    try:
        History(left).commit("doc", TABLE, 0, allow)
        History(right).commit("doc", TABLE, 0, allow)
        with pytest.raises(ValueError, match="scope"):
            History(left).merge("doc", right, 1, 1, allow)
    finally:
        left.close()
        right.close()

    left2 = DocumentStore(tmp_path / "left2.db", "principal", "app")
    right2 = DocumentStore(tmp_path / "right2.db", "principal", "app")
    try:
        History(left2).commit("doc", TABLE, 0, allow)
        History(right2).commit(
            "doc", table(1, [["x", "different"], ["p", "q"]]), 0, allow
        )
        History(left2).commit("doc", table(2, [["left", "y"], ["p", "q"]]), 1, allow)
        with pytest.raises(ValueError, match="common base"):
            History(left2).merge("doc", right2, 1, 2, allow)
    finally:
        left2.close()
        right2.close()
