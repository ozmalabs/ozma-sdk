import pytest

from ozma_sdk.program_handoff import SelectionHandoff
from ozma_sdk.program_selection import SelectionStore
from ozma_sdk.widget_intent import compile_tree


def test_browser_callback_validates_persists_and_rejects_stale(tmp_path):
    records = compile_tree(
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
                id="tree",
                parent="root",
                role="tree",
                label="Tree",
                visible=True,
                enabled=True,
            ),
        ],
    )
    model = {
        "type": "tree",
        "revision": 4,
        "nodes": [{"id": "a", "label": "A", "children": []}],
    }
    store = SelectionStore(
        tmp_path / "handoff.sqlite", lambda _: "alice", lambda *_: True
    )
    handoff = SelectionHandoff(store, "session", records, "tree", model)
    opts = handoff.browser_options()
    assert opts["selections"] == {}

    def select(value, revision):
        return opts["onSelection"](
            dict(
                appId="sample.app",
                revision=records["application"]["revision"],
                model="tree",
                modelRevision=revision,
                selection=value,
            )
        )

    assert select({"id": "a"}, 4) is True
    assert store.load("session", records, "tree", model) == {"id": "a"}
    assert select({"id": "missing"}, 4) is False
    assert select({"id": "a"}, 3) is False
    handoff.detach()
    assert select({"id": "a"}, 4) is False
    store.db.close()


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_native_focus_saves_selection(toolkit, tmp_path):
    import os
    import subprocess
    import sys

    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5")
    # NativeEditor is supplied by the SDK installation/build under test.
    code = r"""
from ozma_sdk.program_editor import NativeEditor
from ozma_sdk.program_selection import SelectionStore
from ozma_sdk.program_handoff import SelectionHandoff
from ozma_sdk.widget_intent import compile_tree
records=compile_tree("sample.app",[dict(id="root",parent=None,role="window",label="Main",visible=True,enabled=True),dict(id="tree",parent="root",role="tree",label="Tree",visible=True,enabled=True)])
model={"type":"tree","revision":1,"nodes":[{"id":"a","label":"A","children":[]}]}
store=SelectionStore(":memory:",lambda _:"alice",lambda *_:True)
editor=NativeEditor(%r,model)
h=SelectionHandoff(store,"s",records,"tree",model).attach(editor)
field=editor.fields[("a",)]
if %r=="gtk4":
 from gi.repository import Gtk,GLib
 win=Gtk.Window();win.set_child(editor.root);win.present();field.grab_focus()
 for _ in range(40):GLib.MainContext.default().iteration(False)
else:
 editor.root.show();field.setFocus();editor._qt_app.processEvents()
assert store.load("s",records,"tree",model)=={"id":"a"}
""" % (toolkit, toolkit)
    env = os.environ.copy()
    env.update(GTK_A11Y="none", QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, timeout=20
    )
    assert result.returncode == 0, result.stderr.decode()
