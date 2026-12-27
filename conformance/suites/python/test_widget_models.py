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


@pytest.mark.parametrize("toolkit", ["qt", "gtk"])
@pytest.mark.parametrize("bad", [None, "", 7, "parent", "bad\0id", pytest.param("x" * 4097, id="oversized")])
def test_invalid_nested_node_id_rejected_before_render(bad, toolkit):
    child = dict(id=bad, label="Same", children=[])
    model = dict(type="tree", revision=1, nodes=[dict(id="parent", label="Same", children=[child])])
    with pytest.raises(ValueError):
        render_model(model, toolkit)


@pytest.fixture
def gtk_tree():
    import os

    if not os.getenv("DISPLAY"):
        pytest.skip("Xvfb required")
    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    model = dict(type="tree", revision=4, nodes=[
        dict(id="parent", label="Group", children=[
            dict(id="node-z", label="Same", children=[]),
            dict(id="node-α", label="Same", children=[]),
        ])
    ])
    tree = render_model(model, "gtk", gtk_tree_ids=True)
    tree.set_name("collection")
    window = Gtk.Window()
    window.set_child(tree)
    window.present()
    tree.expand_all()
    try:
        yield model, tree, tree.get_model()
    finally:
        window.destroy()


def test_gtk_tree_default_unpack_and_per_render_opt_in(gtk_tree):
    model, _, opted = gtk_tree
    for options in ({}, {"gtk_tree_ids": False}):
        default = render_model(model, "gtk", None, **options)
        data = default.get_model()
        assert data.get_n_columns() == len(default.get_columns()) == 1
        for path, expected in (("0", "Group"), ("0:0", "Same"), ("0:1", "Same")):
            (label,) = data[path]
            assert label == expected
        assert tuple(opted["0:1"]) == ("Same", "node-α")


def test_gtk_tree_ids_requires_explicit_matching_option():
    tree = dict(type="tree", revision=1, nodes=[])
    for value in (0, 1, None, "true"):
        with pytest.raises(ValueError, match="gtk_tree_ids"):
            render_model(tree, "gtk", gtk_tree_ids=value)
    with pytest.raises(TypeError):
        render_model(tree, "gtk", None, True)
    with pytest.raises(ValueError, match="gtk_tree_ids"):
        render_model(tree, "qt", gtk_tree_ids=True)
    table = dict(type="table", revision=1, columns=["ID"], rows=[["node-z"]])
    with pytest.raises(ValueError, match="gtk_tree_ids"):
        render_model(table, "gtk", gtk_tree_ids=True)


def test_gtk_tree_selection_uses_model_id(gtk_tree):
    import json
    from ozma_sdk.gtk_intent import translate
    from ozma_sdk.program_selection import SelectionStore

    model, tree, data = gtk_tree
    records = translate(tree, "sample")
    exported = json.dumps(records, ensure_ascii=False)
    assert all(text not in exported for text in ("node-z", "node-α", "Same"))
    store = SelectionStore(":memory:", lambda _: "viewer", lambda *_: True)
    try:
        for path, expected in (("0:0", "node-z"), ("0:1", "node-α")):
            tree.get_selection().select_iter(data.get_iter_from_string(path))
            selected, it = tree.get_selection().get_selected()
            assert selected.get_value(it, 0) == "Same"
            actual = selected.get_value(it, 1)
            assert actual == expected
            store.save(None, records, "collection", model, {"id": actual})
            assert store.load(None, records, "collection", model) == {"id": expected}
        with pytest.raises(ValueError):
            store.save(None, records, "collection", model, {"id": "Same"})
        data.swap(data.get_iter_from_string("0:0"), data.get_iter_from_string("0:1"))
        selected, it = tree.get_selection().get_selected()
        assert selected.get_string_from_iter(it) == "0:0"
        assert selected.get_value(it, 1) == "node-α"
        data.set_value(it, 1, "unknown")
        with pytest.raises(ValueError):
            store.save(None, records, "collection", model, {"id": selected.get_value(it, 1)})
        assert store.load(None, records, "collection", model) == {"id": "node-α"}
    finally:
        store.db.close()


def test_gtk_tree_rename_uses_model_id(gtk_tree):
    from ozma_sdk.widget_edit import propose_edit

    model, _, data = gtk_tree
    it = data.get_iter_from_string("0:1")
    proposal = dict(op="rename", revision=4, id=data.get_value(it, 1),
                    before=data.get_value(it, 0), value="Changed")
    with pytest.raises(PermissionError):
        propose_edit(model, proposal, lambda _: False)
    changed = propose_edit(model, proposal, lambda _: True)
    assert [(n["id"], n["label"]) for n in changed["nodes"][0]["children"]] == [
        ("node-z", "Same"), ("node-α", "Changed")]
    assert data.get_value(it, 0) == "Same" and model["revision"] == 4
    with pytest.raises(ValueError):
        propose_edit(changed, proposal, lambda _: True)


def test_gtk_tree_only_displays_labels(gtk_tree):
    from gi.repository import Gtk

    _, tree, data = gtk_tree
    assert data.get_n_columns() == 2 and data.iter_n_children(None) == 1
    parent = data.get_iter_first()
    assert data.get_value(parent, 1) == "parent" and data.iter_n_children(parent) == 2
    column, = tree.get_columns()
    cell, = column.get_cells()
    assert isinstance(cell, Gtk.CellRendererText) and not cell.get_property("editable")
    assert column.get_area().attribute_get_column(cell, "text") == 0
    for path, label in (("0", "Group"), ("0:0", "Same"), ("0:1", "Same")):
        column.cell_set_cell_data(data, data.get_iter_from_string(path), False, False)
        assert cell.get_property("text") == label
    table = render_model(dict(type="table", revision=4, columns=["ID"], rows=[["node-z"]]), "gtk")
    assert isinstance(table, Gtk.Box)
    assert table.get_last_child().get_first_child().get_label() == "node-z"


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
