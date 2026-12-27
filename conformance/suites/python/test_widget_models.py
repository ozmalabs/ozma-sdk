import pytest

from ozma_sdk.widget_models import render_model, validate_model


@pytest.fixture
def qt_tree():
    import os

    if not os.getenv("DISPLAY") and os.getenv("QT_QPA_PLATFORM") != "offscreen":
        pytest.skip("Qt display or offscreen platform required")
    pytest.importorskip("PyQt5.QtWidgets")
    model = dict(type="tree", revision=4, nodes=[
        dict(id="parent", label="Group", children=[
            dict(id="node-z", label="Same", children=[]),
            dict(id="node-α", label="Same", children=[]),
        ])
    ])
    widget = render_model(model, "qt")
    try:
        yield model, widget
    finally:
        widget.close()
        widget.deleteLater()


def test_qt_tree_selection_uses_model_id(qt_tree):
    import json
    from PyQt5.QtCore import Qt
    from ozma_sdk.program_selection import SelectionStore
    from ozma_sdk.qt_intent import translate

    model, tree = qt_tree
    tree.setObjectName("collection")
    tree.show()
    records = translate(tree, "sample")
    assert "node-z" not in json.dumps(records) and "Same" not in json.dumps(records)
    parent = tree.topLevelItem(0)
    assert parent.data(0, Qt.UserRole) == "parent"
    assert parent.child(0).text(0) == parent.child(1).text(0) == "Same"
    store = SelectionStore(":memory:", lambda _: "viewer", lambda *_: True)
    try:
        for i, expected in enumerate(("node-z", "node-α")):
            item = parent.child(i)
            actual = tree.indexFromItem(item).data(Qt.UserRole)
            assert actual == expected
            store.save(None, records, "collection", model, {"id": actual})
            assert store.load(None, records, "collection", model) == {"id": expected}
        with pytest.raises(ValueError):
            store.save(None, records, "collection", model, {"id": "Same"})
    finally:
        store.db.close()


def test_qt_tree_metadata_is_local_to_tree_items(qt_tree):
    from PyQt5.QtCore import Qt

    _, tree = qt_tree
    item = tree.topLevelItem(0).child(0)
    item.setData(0, Qt.UserRole + 1, "other")
    assert item.data(0, Qt.UserRole) == "node-z"
    assert item.data(0, Qt.DisplayRole) == item.data(0, Qt.EditRole) == "Same"
    assert not item.flags() & Qt.ItemIsEditable
    table = render_model(dict(type="table", revision=4, columns=["ID"], rows=[["node-z"]]), "qt")
    try:
        assert table.item(0, 0).data(Qt.UserRole) is None
    finally:
        table.close()
        table.deleteLater()


def test_qt_tree_rename_uses_model_id(qt_tree):
    from PyQt5.QtCore import Qt
    from ozma_sdk.widget_edit import propose_edit

    model, tree = qt_tree
    item = tree.topLevelItem(0).child(1)
    proposal = dict(op="rename", revision=4, id=item.data(0, Qt.UserRole),
                    before=item.text(0), value="Changed")
    with pytest.raises(PermissionError):
        propose_edit(model, proposal, lambda _: False)
    changed = propose_edit(model, proposal, lambda _: True)
    assert [(n["id"], n["label"]) for n in changed["nodes"][0]["children"]] == [
        ("node-z", "Same"), ("node-α", "Changed")]
    assert item.text(0) == "Same" and model["revision"] == 4
    with pytest.raises(ValueError):
        propose_edit(changed, proposal, lambda _: True)


@pytest.mark.parametrize("bad", [None, "", 7, "parent", "bad\0id", pytest.param("x" * 4097, id="oversized")])
def test_invalid_nested_node_id_rejected_before_render(bad):
    child = dict(id=bad, label="Same", children=[])
    model = dict(type="tree", revision=1, nodes=[dict(id="parent", label="Same", children=[child])])
    with pytest.raises(ValueError):
        render_model(model, "qt")


def test_validates_models_and_preserves_literal_text():
    model = {
        "type": "document",
        "revision": 7,
        "paragraphs": [[{"text": "<b>literal</b>", "bold": True}]],
    }
    assert validate_model(model)["paragraphs"][0][0]["text"] == "<b>literal</b>"
    with pytest.raises(ValueError):
        validate_model(
            {
                "type": "menu",
                "revision": 1,
                "items": [{"id": "x", "label": "X", "enabled": 1}],
            }
        )
    with pytest.raises(ValueError):
        validate_model(
            {
                "type": "tree",
                "revision": 1,
                "nodes": [{"id": "x", "label": "X", "children": []}],
                "callback": "evil",
            }
        )


def test_menu_events_include_revision_and_id():
    calls = []
    m = {
        "type": "menu",
        "revision": 23,
        "items": [{"id": "open", "label": "Open", "enabled": True}],
    }
    with pytest.raises(ValueError):
        render_model(m, "unrecognized", calls.append)


@pytest.mark.parametrize("toolkit", ["gtk", "qt"])
def test_live_render(toolkit):
    import os

    if not os.getenv("DISPLAY"):
        pytest.skip("Xvfb required")
    if toolkit == "gtk":
        pytest.importorskip("gi")
    else:
        pytest.importorskip("PyQt5.QtWidgets")
    import subprocess, sys

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """from ozma_sdk.widget_models import render_model
calls=[]; m={"type":"menu","revision":23,"items":[{"id":"open","label":"Open <b>","enabled":True}]}
w=render_model(m,%r,lambda revision,item_id:calls.append((revision,item_id)))
%s
assert calls==[(23,"open")]
t=render_model({"type":"table","revision":0,"columns":["A"],"rows":[["<script>"]]},%r)
assert t is not None
toolkit=%r
tree=render_model(dict(type='tree',revision=2,nodes=[dict(id='a',label='Parent',children=[dict(id='b',label='Child',children=[])])]),toolkit)
doc=render_model(dict(type='document',revision=3,paragraphs=[[dict(text='<b>literal</b>',bold=True,italic=True)]]),toolkit)
if toolkit=='gtk':
    buf=doc.get_buffer();assert buf.get_text(*buf.get_bounds(),False)=='<b>literal</b>' and not doc.get_editable()
    assert tree.get_model().iter_n_children(None)==1
else:
    assert doc.toPlainText()=='<b>literal</b>' and doc.isReadOnly() and tree.topLevelItem(0).childCount()==1
"""
            % (
                toolkit,
                "w.actions()[0].trigger()"
                if toolkit == "qt"
                else 'w.get_first_child().emit("clicked")',
                toolkit,
                toolkit,
            ),
        ],
        env=os.environ.copy(),
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()
