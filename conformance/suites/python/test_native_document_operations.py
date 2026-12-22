import os
import pytest

from ozma_sdk.delivery_intent import records
from ozma_sdk.document_operations import GridOperations, wire_grid_buttons


def app_record():
    app = {"id": "sheets", "kind": "sheets", "title": "Sheets"}
    app.update(records(app))
    return app


def test_native_grid_operations_execute_shared_javascript():
    pytest.importorskip("gi")
    import gi

    try:
        gi.require_version("JavaScriptCore", "6.0")
        from gi.repository import JavaScriptCore  # noqa: F401
    except (ImportError, ValueError):
        pytest.skip("JavaScriptCore 6.0 unavailable")
    app = app_record()
    delivered = []
    source = {"version": 1, "rows": 2, "cols": 2, "cells": [["1", "2"], ["", ""]]}
    runner = GridOperations(
        app,
        source,
        lambda value: delivered.append(value) or True,
        authorize=lambda op, rev: True,
    )
    result = runner.dispatch("sum-range", 0, 0, 0, 1)
    assert result["cells"][1][0] == "=SUM(A1:B1)"
    assert delivered == [result]
    assert source["cells"][1][0] == ""


def test_denial_and_stale_revision_do_not_deliver():
    pytest.importorskip("gi")
    app = app_record()
    seen = []
    runner = GridOperations(
        app,
        {"version": 1, "rows": 1, "cols": 1, "cells": [[""]]},
        seen.append,
        authorize=lambda *_: False,
    )
    assert runner.dispatch("insert-row", 0, 0) is False
    assert seen == []
    runner.revision = "stale"
    with pytest.raises(ValueError, match="stale"):
        runner.dispatch("insert-row", 0, 0)


@pytest.mark.parametrize("backend", ["gtk4", "pyqt5"])
def test_buttons_wire_to_operation_dispatch(backend):
    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    gi = pytest.importorskip("gi")
    if backend == "gtk4":
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        button = Gtk.Button(label="Insert row above")
        click = lambda: button.emit("clicked")
    else:
        Q = pytest.importorskip("PyQt5.QtWidgets")
        app = Q.QApplication.instance() or Q.QApplication([])
        button = Q.QPushButton("Insert row above")
        click = button.click
    delivered = []
    data = dict(version=1, rows=2, cols=1, cells=[["first"], ["last"]])
    ops = GridOperations(
        app_record(),
        data,
        lambda value: delivered.append(value) or True,
        authorize=lambda *_: True,
    )
    wire_grid_buttons({"insert-row": button}, ops, lambda: (1, 0))
    click()
    assert delivered[-1]["cells"] == [["first"], [""], ["last"]]
    assert ops.dispatch("delete-row", 1, 0) is False
    ops.confirm = lambda event, revision: event["row"] == 1
    assert ops.dispatch("delete-row", 1, 0) == data
    assert len(delivered) == 2
