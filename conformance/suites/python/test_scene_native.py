import os

import pytest

from ozma_sdk.scene_native import NativeScene


SCENE = {
    "schema": "org.ozma.scene/1",
    "width": 800,
    "height": 600,
    "nodes": [
        {
            "id": "box",
            "kind": "rect",
            "x": 2,
            "y": 3,
            "width": 40,
            "height": 30,
            "color": "#123456",
            "text": "",
            "scale": 1,
            "rotation": 0,
            "opacity": 1,
            "parent": None,
        },
        {
            "id": "label",
            "kind": "text",
            "x": 5,
            "y": 7,
            "width": 50,
            "height": 20,
            "color": "#123456",
            "text": "hello",
            "scale": 1,
            "rotation": 0,
            "opacity": 1,
            "parent": "box",
        },
    ],
}


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_native_scene(toolkit):
    import subprocess, sys

    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5")
    subprocess.run([sys.executable, __file__, toolkit], check=True, timeout=20)


if __name__ == "__main__":
    import sys

    toolkit = sys.argv[1]
    view = NativeScene(toolkit, SCENE)
    view.apply({"box": {"x": 20}})
    assert view.scene["nodes"][0]["x"] == 20 and SCENE["nodes"][0]["x"] == 2
    spec = {
        "schema": "org.ozma.temporal/1",
        "durationMs": 50,
        "easing": "linear",
        "tracks": [{"target": "box", "property": "x", "from": 2, "to": 90}],
    }
    view.retarget(spec)
    assert view.nodes["box"]["x"] == 20
    if toolkit == "gtk4":
        from gi.repository import Gtk, GLib

        win = Gtk.Window()
        win.set_child(view.root)
        win.present()
        loop = GLib.MainLoop()
        GLib.timeout_add(250, loop.quit)
        loop.run()
        import cairo

        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 800, 600)
        view._draw_gtk(None, cairo.Context(surface), 800, 600)
        assert surface.get_data()[4 * (5 * 800 + 92) + 3] > 0
        first = bytes(surface.get_data())
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 800, 600)
        view._draw_gtk(None, cairo.Context(surface), 800, 600)
        assert bytes(surface.get_data()) == first
        stats = view.cache_stats()
        assert (
            stats["hits"] > 0
            and stats["entries"] > 0
            and stats["bytes"] <= 4 * 1024 * 1024
        )
    else:
        from PyQt5.QtCore import QTimer

        view.root.show()
        QTimer.singleShot(250, view._app.quit)
        view._app.exec_()
        assert view.root.grab().toImage().pixelColor(92, 5).name() == "#123456"
        first = view.root.grab().toImage()
        view.root.repaint()
        second = view.root.grab().toImage()
        assert first == second
        stats = view.cache_stats()
        assert (
            stats["hits"] > 0
            and stats["entries"] > 0
            and stats["bytes"] <= 4 * 1024 * 1024
        )
    assert view.nodes["box"]["x"] == 90
    assert stats["entries"] >= 2
    for i in range(6):
        view._cached_raster(("budget", i), lambda: (object(), 1024 * 1024))
    assert (
        view.cache_stats()["entries"] == 4
        and view.cache_stats()["bytes"] == 4 * 1024 * 1024
    )
    view.play(
        [dict(delayMs=10, durationMs=100, easing="linear", to={"box": {"x": 33}})],
        reduced_motion=True,
    )
    assert view.nodes["box"]["x"] == 33
    view.stop()
