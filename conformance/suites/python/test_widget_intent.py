"""Live toolkit imports run independently to isolate toolkit event loops."""

import json, os, subprocess, sys
from pathlib import Path
import pytest
from ozma_sdk.widget_intent import PROFILE, compile_tree


def test_unbound_and_disabled():
    node = dict(
        id="save", parent=None, visible=True, enabled=False, label="Save", role="button"
    )
    spec = dict(
        contract="editor",
        operation="save",
        revision="1",
        permissions=["write"],
        confirmation=True,
    )
    for bindings in (None, {"save": spec}):
        intent = compile_tree("editor", [node], bindings)["intent"]
        assert not intent["controls"] and intent["extensions"][PROFILE]["diagnostics"]
    with pytest.raises(ValueError):
        compile_tree("editor", [node], {"other": spec})
    with pytest.raises(ValueError):
        compile_tree("editor", [node] * 257)


def test_toolkit_parity():
    if not os.getenv("DISPLAY"):
        pytest.skip("run under Xvfb with GTK4 and Qt Widgets")
    pytest.importorskip("gi")
    pytest.importorskip("PyQt5.QtWidgets")
    import jsonschema

    results = []
    for toolkit in ("gtk", "qt"):
        raw = subprocess.check_output([sys.executable, __file__, toolkit], timeout=20)
        assert b"PRIVATE" not in raw
        result = json.loads(raw)
        for key, schema in [
            ("application", "application"),
            ("intent", "interface-intent"),
        ]:
            path = (
                Path(__file__).resolve().parents[3]
                / "spec/schemas/display"
                / f"{schema}-draft-1.schema.json"
            )
            jsonschema.validate(result[key], json.loads(path.read_text()))
        assert [c["id"] for c in result["intent"]["controls"]] == ["name", "ok", "save"]
        assert result["intent"]["extensions"][PROFILE]["diagnostics"] == [
            {"id": "password", "reason": "unsupported"}
        ]
        results.append(result)
    assert results[0] == results[1]


if __name__ == "__main__":
    if sys.argv[1] == "gtk":
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
        from ozma_sdk.gtk_intent import translate

        win = Gtk.Window()
        root = Gtk.Box()
        win.set_child(root)
        children = [
            Gtk.Label(label="Title"),
            Gtk.Entry(placeholder_text="Name"),
            Gtk.CheckButton(label="OK"),
            Gtk.Button(label="Save"),
            Gtk.Entry(visibility=False),
        ]
        for widget in children:
            root.append(widget)
        children[1].set_text("PRIVATE")
        children[4].set_text("PRIVATE")
        name = lambda w, k: w.set_name(k)
        win.present()
    else:
        from PyQt5 import QtWidgets as Q
        from ozma_sdk.qt_intent import translate

        app = Q.QApplication([])
        root = Q.QWidget()
        layout = Q.QVBoxLayout(root)
        children = [
            Q.QLabel("Title"),
            Q.QLineEdit(),
            Q.QCheckBox("OK"),
            Q.QPushButton("Save"),
            Q.QLineEdit(),
        ]
        for widget in children:
            layout.addWidget(widget)
        children[1].setPlaceholderText("Name")
        children[1].setText("PRIVATE")
        children[4].setEchoMode(Q.QLineEdit.Password)
        children[4].setText("PRIVATE")
        name = lambda w, k: w.setObjectName(k)
        root.show()
    for widget, key in zip(
        [root, *children], ["root", "title", "name", "ok", "save", "password"]
    ):
        name(widget, key)
    bindings = {
        k: dict(
            contract="editor",
            revision="1",
            operation=k,
            permissions=["write"],
            confirmation=True,
        )
        for k in ("name", "ok", "save")
    }
    print(json.dumps(translate(root, "editor", bindings=bindings)))
