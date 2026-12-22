import pytest

from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_merge import apply, preview


TABLE = {"type": "table", "revision": 1, "columns": ["a", "b"], "rows": [["x", "y"]]}
DOC = {
    "type": "document",
    "revision": 1,
    "paragraphs": [[{"text": "one"}, {"text": "two"}]],
}


def branches(tmp_path, model):
    stores = [
        DocumentStore(tmp_path / name, "principal", "app")
        for name in ("base.db", "left.db", "right.db")
    ]
    for store in stores:
        store.save("doc", model, 0)
    return stores, stores[0].load("doc")


def test_disjoint_cell_edits_preview_apply_and_authorize(tmp_path):
    (base_store, left, right), base = branches(tmp_path, TABLE)
    try:
        left.save("doc", {**TABLE, "revision": 2, "rows": [["left", "y"]]}, 1)
        right.save("doc", {**TABLE, "revision": 2, "rows": [["x", "right"]]}, 1)
        p = preview(
            {"doc": base},
            left,
            right,
            ["doc"],
            base_versions={"doc": 1},
            left_versions={"doc": 2},
            right_versions={"doc": 2},
        )
        assert p["documents"]["doc"]["conflicts"] == []
        calls = []
        assert apply(p, lambda *args: calls.append(args) or True) == {"doc": 3}
        assert left.load("doc")["model"]["rows"] == [["left", "right"]]
        assert len(calls) == 1
    finally:
        for store in (base_store, left, right):
            store.close()


def test_document_run_conflict_preserved_and_not_applied(tmp_path):
    stores, base = branches(tmp_path, DOC)
    _, left, right = stores
    try:
        left.save(
            "doc",
            {**DOC, "revision": 2, "paragraphs": [[{"text": "left"}, {"text": "two"}]]},
            1,
        )
        right.save(
            "doc",
            {
                **DOC,
                "revision": 2,
                "paragraphs": [[{"text": "right"}, {"text": "two"}]],
            },
            1,
        )
        p = preview(
            {"doc": base},
            left,
            right,
            ["doc"],
            base_versions={"doc": 1},
            left_versions={"doc": 2},
            right_versions={"doc": 2},
        )
        assert p["documents"]["doc"]["conflicts"] == [("run", 0, 0)]
        with pytest.raises(ValueError, match="conflicts"):
            apply(p, lambda *_: True)
        assert left.load("doc")["version"] == 2
    finally:
        for store in stores:
            store.close()


def test_stale_race_and_denial(tmp_path):
    stores, base = branches(tmp_path, TABLE)
    _, left, right = stores
    try:
        left.save("doc", {**TABLE, "revision": 2, "rows": [["L", "y"]]}, 1)
        right.save("doc", {**TABLE, "revision": 2, "rows": [["x", "R"]]}, 1)
        args = ({"doc": base}, left, right, ["doc"])
        kwargs = dict(
            base_versions={"doc": 1},
            left_versions={"doc": 2},
            right_versions={"doc": 2},
        )
        p = preview(*args, **kwargs)
        with pytest.raises(PermissionError):
            apply(p, lambda *_: False)
        p["documents"]["doc"]["model"]["rows"][0][0] = "unreviewed"
        with pytest.raises(ValueError, match="stale"):
            apply(p, lambda *_: True)
        p = preview(*args, **kwargs)
        left.save("doc", {**TABLE, "revision": 3, "rows": [["new", "y"]]}, 2)
        with pytest.raises(ValueError, match="stale"):
            apply(p, lambda *_: True)
    finally:
        for store in stores:
            store.close()
