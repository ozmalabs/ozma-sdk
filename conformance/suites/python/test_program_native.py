import os

import pytest

from ozma_sdk.program_native import ProgramBar
from ozma_sdk.widget_intent import compile_tree


def records():
    nodes = [
        dict(
            id="win",
            parent=None,
            role="window",
            label="Main",
            visible=True,
            enabled=True,
        ),
        dict(
            id="grp",
            parent="win",
            role="group",
            label="File",
            visible=True,
            enabled=True,
        ),
        dict(
            id="save",
            parent="grp",
            role="button",
            label="Save",
            visible=True,
            enabled=True,
        ),
    ]
    return compile_tree(
        "editor",
        nodes,
        {
            "save": dict(
                contract="editor",
                revision="1",
                operation="save",
                permissions=[],
                confirmation=True,
            )
        },
    )


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_native_activation_and_stale_controls(toolkit):
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        pytest.skip("native toolkit test requires Xvfb or a display")
    if toolkit == "gtk4":
        pytest.importorskip("gi")
        import gi

        try:
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            pytest.skip("GTK4 unavailable")
    else:
        pytest.importorskip("PyQt5")
        from PyQt5 import QtWidgets

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    seen = []

    def click(button):
        if toolkit == "gtk4":
            button.emit("clicked")
        elif hasattr(button, "trigger"):
            button.trigger()
        else:
            button.click()

    def enabled(b):
        return b.isEnabled() if toolkit == "qt5" else b.get_sensitive()

    readonly = ProgramBar(toolkit, records())
    assert not enabled(readonly.buttons["save"])
    approved = False
    bar = ProgramBar(
        toolkit,
        records(),
        rules={"save": {"when": {"ready": True}}},
        authorize=lambda _: True,
        confirm=lambda _: approved,
        dispatch=lambda r: seen.append(r) or True,
    )
    root = bar.root
    assert not enabled(bar.buttons["save"])
    bar.set_state({"ready": True})
    click(bar.buttons["save"])
    assert not seen
    approved = True
    for i, mode in enumerate(["office", "docs", "native"], 1):
        stale = bar.buttons["save"]
        bar.set_layout(mode)
        assert root is bar.root
        click(stale)
        assert len(seen) == i - 1
        click(bar.buttons["save"])
        assert len(seen) == i
        if mode == "office":
            assert (
                isinstance(root.get_first_child(), Gtk.Notebook)
                if toolkit == "gtk4"
                else root.findChild(QtWidgets.QTabWidget)
            )
        if mode == "docs":
            assert (
                isinstance(root.get_first_child().get_first_child(), Gtk.MenuButton)
                if toolkit == "gtk4"
                else root.findChild(QtWidgets.QMenuBar)
            )
    bar.authorize = lambda _: False
    click(bar.buttons["save"])
    assert len(seen) == 3


def test_explicit_authorization_required():
    with pytest.raises((ImportError, ModuleNotFoundError, ValueError)):
        ProgramBar("missing", records())
