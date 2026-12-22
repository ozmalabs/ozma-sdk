import pytest
from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_autosave import WidgetAutosave

MODEL = {"type": "table", "revision": 1, "columns": ["A"], "rows": [["old"]]}


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def edit(value, revision=1):
    return {
        "revision": revision,
        "op": "cell",
        "row": 0,
        "column": 0,
        "before": "old" if revision == 1 else "new",
        "value": value,
    }


def test_idle_max_wait_leave_and_restart(tmp_path):
    clock = Clock()
    db = tmp_path / "store"
    store = DocumentStore(db, "alice", "editor")
    store.save("doc", MODEL, 0)
    auth = lambda *_: True
    auto = WidgetAutosave(store, "doc", auth, clock=clock)
    auto.propose(edit("new"))
    clock.now = 0.2
    assert not auto.tick()
    store.close()
    store = DocumentStore(db, "alice", "editor")
    auto = WidgetAutosave(store, "doc", auth, clock=clock)
    assert auto.draft["rows"] == [["new"]]
    assert auto.flush() == 2
    assert store.load("doc")["model"]["rows"] == [["new"]]
    store.close()


def test_stale_and_save_revocation_preserve_draft(tmp_path):
    store = DocumentStore(tmp_path / "store", "alice", "editor")
    store.save("doc", MODEL, 0)
    allowed = True

    def auth(*_):
        return allowed

    auto = WidgetAutosave(store, "doc", auth, clock=Clock())
    auto.propose(edit("new"))
    allowed = False
    with pytest.raises(PermissionError):
        auto.flush()
    assert auto.draft["rows"] == [["new"]]
    allowed = True
    store.save("doc", {**MODEL, "revision": 2, "rows": [["other"]]}, 1)
    with pytest.raises(ValueError, match="stale"):
        auto.flush()
    assert auto.conflict["rows"] == [["new"]]
    store.close()
    with DocumentStore(tmp_path / "store", "alice", "editor") as reopened:
        recovered = WidgetAutosave(reopened, "doc", auth)
        assert recovered.conflict["rows"] == [["new"]]
        assert recovered.resolve(2, dict(recovered.conflict, revision=3)) == 3
        assert WidgetAutosave(reopened, "doc", auth).conflict is None


def test_concurrent_journal_and_deadlines(tmp_path):
    clock = Clock()
    with DocumentStore(tmp_path / "store", "alice", "editor") as store:
        store.save("doc", MODEL, 0)

        def session():
            return WidgetAutosave(store, "doc", lambda *_: True, clock=clock)

        first, stale = session(), session()
        first.propose(edit("new"))
        with pytest.raises(ValueError, match="stale draft"):
            stale.propose(edit("other"))
        stale = session()
        for i in range(1, 11):
            clock.now = i * 0.5
            first.propose(
                dict(
                    edit("new", i + 1),
                    before="new" if i == 1 else str(i - 1),
                    value=str(i),
                )
            )
            if i == 1:
                with pytest.raises(ValueError, match="stale draft"):
                    stale.flush()
            assert first.tick() == (i == 10)
        assert store.load("doc")["version"] == 2
        first.propose(dict(edit("next", 12), before="10"))
        clock.now += 0.7
        assert first.tick()
        first.propose(dict(edit("last", 13), before="next"))
        assert first.event("leave") == 4
