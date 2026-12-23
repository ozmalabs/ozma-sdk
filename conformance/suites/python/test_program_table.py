import os
import pytest

from ozma_sdk.program_table import NativeTable

pytestmark=pytest.mark.skipif(not (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')),reason='native display required')


def model():
    return {
        "type": "table",
        "revision": 2,
        "columns": ["Name", "Kind"],
        "rows": [["Zed", "x"], ["Ada", "y"], ["Moe", "x"]],
    }


def test_filter_sort_and_original_index_edit():
    pytest.importorskip('PyQt5.QtWidgets')
    calls = []
    table = NativeTable(
        "qt5",
        model(),
        commit=lambda p: (
            calls.append(p)
            or {
                **model(),
                "revision": 3,
                "rows": [["Zed", "x"], ["Ada", "Y"], ["Moe", "x"]],
            }
        ),
    )
    table.sort(0)
    assert table.rows == [1, 2, 0]
    table.set_filter("a")
    assert table.rows == [1]
    assert table.edit(0, 1, "Y")
    assert calls[0]["row"] == 1 and calls[0]["before"] == "y"
    assert table.rows == [1]


def test_read_only_and_stale_control_rejection():
    pytest.importorskip('PyQt5.QtWidgets')
    table = NativeTable("qt5", model())
    assert table.edit(0, 0, "new") is False
    writable = NativeTable("qt5", model(), commit=lambda _: False)
    assert writable.edit(0, 0, "new") is False
    with pytest.raises(IndexError):
        writable.edit(99, 0, "new")


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_native_root_filter_and_header_sort(toolkit):
    pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5.QtWidgets")
    table = NativeTable(toolkit, model())
    assert table.root is not None
    table.set_filter("moe")
    assert table.rows == [2]
    table.set_filter("")
    table.sort(0, True)
    assert table.rows == [0, 2, 1]
