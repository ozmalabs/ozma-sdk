import pytest
from ozma_sdk.program_selection import SelectionStore
from ozma_sdk.widget_intent import compile_tree


def fixture_records(revision="1", visible=True):
    return compile_tree(
        "sample.app",
        [
            dict(
                id="root",
                parent=None,
                role="window",
                label="Main",
                visible=True,
                enabled=True,
            ),
            dict(
                id="grid",
                parent="root",
                role="table",
                label="Grid",
                visible=visible,
                enabled=True,
            ),
        ],
    )


def model(revision=1, cell="secret model data"):
    return {
        "type": "table",
        "revision": revision,
        "columns": ["Name"],
        "rows": [[cell]],
    }


def test_selection_isolated_and_survives_store_restart(tmp_path):
    path = tmp_path / "selection.sqlite"
    calls = []

    def authorize(actor, action, app_id, key):
        calls.append((actor, action, app_id, key))
        return True

    store = SelectionStore(path, lambda session: session, authorize)
    records = fixture_records()
    store.save("alice", records, "grid", model(), {"row": 0, "column": 0})
    assert store.load("alice", records, "grid", model()) == {"row": 0, "column": 0}
    store.db.close()

    reopened = SelectionStore(path, lambda session: session, authorize)
    assert reopened.load("alice", records, "grid", model()) == {"row": 0, "column": 0}
    assert reopened.load("bob", records, "grid", model()) is None
    assert [entry[1] for entry in calls] == ["write", "read", "read", "read"]
    stored = " ".join(
        str(row) for row in reopened.db.execute("SELECT * FROM program_selection")
    )
    assert "secret model data" not in stored
    reopened.db.close()


def test_stale_revision_model_and_visibility_are_rejected(tmp_path):
    store = SelectionStore(
        tmp_path / "selection.sqlite", lambda _: "alice", lambda *_: True
    )
    records = fixture_records()
    store.save("s", records, "grid", model(), {"row": 0, "column": 0})
    assert store.load("s", records, "grid", model(revision=2)) is None
    assert store.load("s", records, "grid", model()) == {"row": 0, "column": 0}
    with pytest.raises(ValueError):
        store.save(
            "s",
            fixture_records(visible=False),
            "grid",
            model(),
            {"row": 0, "column": 0},
        )
    with pytest.raises(ValueError):
        store.save("s", records, "grid", model(), {"row": 1, "column": 0})
    store.db.close()


def test_authorization_must_return_exact_true(tmp_path):
    store = SelectionStore(
        tmp_path / "selection.sqlite", lambda _: "alice", lambda *_: 1
    )
    with pytest.raises(PermissionError):
        store.load("s", fixture_records(), "grid", model())
    store.db.close()
