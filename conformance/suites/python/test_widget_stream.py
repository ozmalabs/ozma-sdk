import json, os, subprocess, sys
import pytest
from ozma_sdk.widget_intent import compile_tree, PROFILE
from ozma_sdk.widget_stream import Observer, apply, authorized_dispatch


def form():
    return [
        dict(
            id=k,
            parent=None if k == "root" else "root",
            label=label,
            role=r,
            visible=True,
            enabled=True,
        )
        for k, r, label in [
            ("root", "group", ""),
            ("title", "label", "Title"),
            ("name", "text-input", "Name"),
            ("ok", "toggle", "OK"),
            ("save", "button", "Save"),
        ]
    ]


bindings = {
    "save": dict(
        contract="editor",
        operation="save",
        permissions=["write"],
        revision="1",
        confirmation=True,
    )
}


def test_stream_and_authorization():
    nodes = form()
    frames = []
    obs = Observer(lambda: compile_tree("editor", nodes, bindings), frames.append)
    assert obs.tick() and not obs.tick()
    base = apply(None, frames[0])
    nodes[1]["label"] = "Changed"
    assert obs.tick()
    current = apply(base, frames[1])
    assert current == compile_tree("editor", nodes, bindings)
    assert len(json.dumps(frames[1])) < len(json.dumps(frames[0]))
    with pytest.raises(ValueError):
        apply(current, frames[1])
    called = []
    allow = [True]
    revision = [current["application"]["revision"]]
    dispatch = authorized_dispatch(
        current,
        lambda: revision[0],
        lambda *args: allow[0],
        lambda *args: True,
        lambda *args: called.append(args),
    )
    dispatch("save", None)
    allow[0] = False
    with pytest.raises(PermissionError):
        dispatch("save", None)
    allow[0] = True
    revision[0] = "old"
    with pytest.raises(PermissionError):
        dispatch("save", None)
    assert len(called) == 1


def test_live_bridge():
    if not os.getenv("DISPLAY"):
        pytest.skip("Xvfb required")
    pytest.importorskip("gi")
    pytest.importorskip("PyQt5")
    records = compile_tree("editor", form(), bindings)
    for toolkit in ("gtk", "qt", "gtk"):
        result = subprocess.check_output(
            [sys.executable, __file__, toolkit],
            input=json.dumps(records).encode(),
            timeout=20,
        )
        assert json.loads(result) == records
        records = json.loads(result)


def test_draft_bridge():
    if not os.getenv("DISPLAY"):
        pytest.skip("Xvfb required")
    pytest.importorskip("gi")
    pytest.importorskip("PyQt5")
    subprocess.run([sys.executable, __file__, "draft"], check=True, timeout=20)


def draft_bridge():
    from ozma_sdk import gtk_intent, qt_intent
    from ozma_sdk.widget_session import Drafts
    from PyQt5.QtWidgets import QApplication, QLineEdit

    app = QApplication([])
    records = compile_tree("editor", form())
    root = gtk_intent.render(records)
    qt = qt_intent.render(records)
    app.processEvents()
    entry = root.get_first_child().get_next_sibling()
    line = qt.findChild(QLineEdit, "name")
    entry.set_text("a📝draft")
    entry.select_region(1, 3)
    draft = Drafts(records, ["name"])
    draft.capture(records, {"name": entry})
    draft.restore(records, {"name": line})
    assert line.selectedText() == "📝d"
    draft.capture(records, {"name": line})
    entry.set_text("conflict")
    with pytest.raises(ValueError):
        draft.restore(records, {"name": entry})
    entry.set_text("")
    draft.restore(records, {"name": entry})
    assert entry.get_selection_bounds() == (1, 3)
    entry.set_visibility(False)
    with pytest.raises(PermissionError):
        draft.capture(records, {"name": entry})
    nodes = [
        dict(
            id=f"n{i}",
            parent="n0" if i else None,
            role=role,
            label="",
            visible=True,
            enabled=True,
        )
        for i, role in enumerate(
            (
                "group",
                "range",
                "text-area",
                "list",
                "tree",
                "table",
                "progress",
                "choice",
            )
        )
    ]
    records = compile_tree("demo", nodes)
    for tk in (gtk_intent, qt_intent):
        root = tk.render(records)
        app.processEvents()
        assert tk.translate(root, "demo") == records


if __name__ == "__main__":
    if sys.argv[1] == "draft":
        draft_bridge()
        sys.exit()
    events = []
    frames = []
    original = json.load(sys.stdin)
    if sys.argv[1] == "gtk":
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk, GLib
        from ozma_sdk import gtk_intent as toolkit

        root = toolkit.render(original, dispatch=lambda *args: events.append(args))
        save = root.get_last_child()
        title = root.get_first_child()
        save.emit("clicked")

        def update():
            title.set_label("Updated")
            loop = GLib.MainLoop()
            GLib.timeout_add(200, loop.quit)
            loop.run()
    else:
        from PyQt5 import QtWidgets as Q, QtCore
        from ozma_sdk import qt_intent as toolkit

        app = Q.QApplication([])
        root = toolkit.render(original, dispatch=lambda *args: events.append(args))
        app.processEvents()
        root.findChild(Q.QPushButton, "save").click()

        def update():
            root.findChild(Q.QLabel, "title").setText("Updated")
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(200, loop.quit)
            loop.exec_()

    assert events == [("save", None)]
    stop = toolkit.watch(
        root, "editor", frames.append, bindings=bindings, interval_ms=60000
    )
    update()
    stop()
    assert len(frames) == 2
    base = apply(None, frames[0])
    result = apply(base, frames[1])
    from ozma_sdk.widget_destination import Destination

    receiver = Destination(
        toolkit,
        "editor",
        preserve=["name"],
        mount=lambda old, new: None,
        dispatch_factory=lambda records: lambda *args: events.append(args),
    )
    receiver.receive(frames[0])
    old = receiver.root
    if sys.argv[1] == "gtk":
        old.get_first_child().get_next_sibling().set_text("local")
    else:
        old.findChild(Q.QLineEdit, "name").setText("local")
    receiver.receive(frames[1])
    assert receiver.records == result
    assert receiver.root is old
    if sys.argv[1] == "gtk":
        old.get_last_child().emit("clicked")
        assert receiver.root.get_first_child().get_next_sibling().get_text() == "local"
    else:
        old.findChild(Q.QPushButton, "save").click()
        assert receiver.root.findChild(Q.QLineEdit, "name").text() == "local"
    assert events == [("save", None)] * 2
    nodes = result["intent"]["extensions"][PROFILE]["nodes"]
    extra = dict(nodes[1], id="footer", role="group", label="")
    layout = [nodes[0], extra, dict(nodes[1], parent="footer"), *nodes[2:]]
    observer = Observer(
        lambda: compile_tree("editor", layout, bindings),
        receiver.receive,
    )
    observer.previous = result
    observer.tick()
    assert receiver.root is old
    assert toolkit.translate(old, "editor", bindings=bindings) == receiver.records
    layout = [nodes[0], nodes[2], nodes[1], *nodes[3:]]
    observer.tick()
    assert receiver.root is old
    if sys.argv[1] == "gtk":
        assert old.get_first_child().get_text() == "local"
    else:
        assert old.layout().itemAt(0).widget().text() == "local"
    layout = nodes + [dict(nodes[1], id="newbutton", role="button")]
    observer.tick()
    assert receiver.root is not old
    if sys.argv[1] == "gtk":
        old.get_last_child().emit("clicked")
    else:
        old.findChild(Q.QPushButton, "save").click()
    assert events == [("save", None)] * 2
    assert result["intent"]["extensions"][PROFILE]["nodes"][1]["label"] == "Updated"
    print(json.dumps(base))
