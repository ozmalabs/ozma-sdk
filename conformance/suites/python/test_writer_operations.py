import os
from copy import deepcopy

import pytest

from ozma_sdk.delivery_intent import records
from ozma_sdk.writer_operations import WriterOperations, wire_writer_buttons


def test_review_decision_and_shape_controls(_javascriptcore):
    from ozma_sdk.writer_operations import SuggestionOperations, ShapeOperations

    events = []
    ops = SuggestionOperations(
        app_record(),
        {"text": "apple"},
        lambda _: True,
        authorize=lambda e, r: events.append(e) or True,
        principal_for_session={"a": "Alice", "b": "Bob"}.__getitem__,
    )
    assert (
        ops.dispatch("suggest", "a", start=0, end=5, value="pear")["suggestions"][0][
            "author"
        ]
        == "Alice"
    )
    assert ops.dispatch("accept", "b", subject=1) is False
    ops.confirm = lambda event, rev: event["actor"] == "Bob"
    assert ops.dispatch("accept", "b", subject=1)["runs"] == [{"text": "pear"}]
    assert events[-1]["actor"] == "Bob"
    app = dict(id="canvas", kind="canvas", title="Canvas")
    app.update(records(app))
    items = [dict(id=str(i), x=x, y=i, w=i + 1, h=2) for i, x in enumerate([0, 7, 10])]
    ops = ShapeOperations(
        app, {"items": items}, lambda _: True, authorize=lambda *_: True
    )
    ids = ["0", "1", "2"]
    for op, coord, expected in [
        ("distribute-horizontal", "x", [0, 5, 10]),
        ("align-right-edges", "x", [12, 11, 10]),
        ("align-bottom", "y", [2, 2, 2]),
        ("align-shapes", "x", [10, 10, 10]),
        ("align-top", "y", [2, 2, 2]),
    ]:
        assert [it[coord] for it in ops.dispatch(op, ids)["items"]] == expected
    with pytest.raises(ValueError):
        ops.dispatch("align-top", ["0", "0"])


def app_record():
    app = {"id": "writer", "kind": "writer", "title": "Writer"}
    app.update(records(app))
    return app


def make_runner(source, delivered, authorize=lambda *_: True, app=None):
    return WriterOperations(
        app if app is not None else app_record(),
        source,
        lambda value: delivered.append(value) or True,
        authorize=authorize,
    )


@pytest.fixture(scope="module")
def _javascriptcore():
    pytest.importorskip("gi")
    import gi

    try:
        gi.require_version("JavaScriptCore", "6.0")
        from gi.repository import JavaScriptCore  # noqa: F401
    except (ImportError, ValueError):
        pytest.skip("JavaScriptCore 6.0 unavailable")


def test_native_writer_operations_execute_shared_javascript(_javascriptcore):
    delivered = []
    source = {"runs": [{"tag": "p", "children": [{"text": "Hello world"}]}]}
    runner = make_runner(source, delivered)
    result = runner.dispatch("font-family", 6, 11, "Georgia")
    assert result["runs"][0]["children"] == [
        {"text": "Hello "},
        {"tag": "span", "font": "Georgia", "children": [{"text": "world"}]},
    ]
    assert delivered == [result]
    assert source == {"runs": [{"tag": "p", "children": [{"text": "Hello world"}]}]}


def test_native_writer_operations_cover_all_tasks(_javascriptcore):
    delivered = []
    source = {
        "runs": [
            {"tag": "p", "children": [{"text": "abcd"}]},
            {"tag": "p", "children": [{"text": "efgh"}]},
        ]
    }

    runner = make_runner(deepcopy(source), delivered)
    result = runner.dispatch("font-size", 1, 3, "24px")
    assert result["runs"][0]["children"] == [
        {"text": "a"},
        {"tag": "span", "size": "24px", "children": [{"text": "bc"}]},
        {"text": "d"},
    ]
    assert result["runs"][1]["children"] == [{"text": "efgh"}]

    runner = make_runner(deepcopy(source), delivered)
    result = runner.dispatch("align-center", 2, 5)
    assert [run.get("align") for run in result["runs"]] == ["center", "center"]

    runner = make_runner(deepcopy(source), delivered)
    result = runner.dispatch("align-right", 4, 8)
    assert "align" not in result["runs"][0]
    assert result["runs"][1]["align"] == "right"

    runner = make_runner(deepcopy(source), delivered)
    result = runner.dispatch("indent-paragraph", 0, 1)
    assert result["runs"][0]["indent"] == "1"
    assert "indent" not in result["runs"][1]

    runner = make_runner(
        {"runs": [{"tag": "p", "indent": "2", "children": [{"text": "x"}]}]}, delivered
    )
    assert runner.dispatch("outdent-paragraph", 0, 1)["runs"][0]["indent"] == "1"
    assert delivered and all(item is not None for item in delivered)


def test_native_writer_operations_align_respects_paragraph_boundaries(_javascriptcore):
    delivered = []
    source = {
        "runs": [
            {"tag": "p", "children": [{"text": "abcd"}]},
            {"tag": "p", "children": [{"text": "efgh"}]},
        ]
    }
    runner = make_runner(source, delivered)
    result = runner.dispatch("align-left", 0, 4)
    assert result["runs"][0]["align"] == "left"
    assert "align" not in result["runs"][1]
    result = runner.dispatch("align-center", 4, 8)
    assert result["runs"][0]["align"] == "left"
    assert result["runs"][1]["align"] == "center"


def test_native_writer_operations_empty_paragraph_selection(_javascriptcore):
    delivered = []
    runner = make_runner(
        {
            "runs": [
                {"tag": "p", "children": [{"text": "abcd"}]},
                {"tag": "p", "children": [{"text": "efgh"}]},
            ]
        },
        delivered,
    )
    result = runner.dispatch("align-left", 2, 2)
    assert result["runs"][0]["align"] == "left"
    assert "align" not in result["runs"][1]


def test_native_writer_operations_indent_caps_and_outdent_removes(_javascriptcore):
    delivered = []
    runner = make_runner(
        {"runs": [{"tag": "p", "indent": "8", "children": [{"text": "x"}]}]}, delivered
    )
    assert runner.dispatch("indent-paragraph", 0, 1)["runs"][0]["indent"] == "8"
    runner = make_runner(
        {"runs": [{"tag": "p", "indent": "1", "children": [{"text": "x"}]}]}, delivered
    )
    assert "indent" not in runner.dispatch("outdent-paragraph", 0, 1)["runs"][0]


def test_native_writer_operations_use_utf16_offsets(_javascriptcore):
    delivered = []
    runner = make_runner(
        {"runs": [{"tag": "p", "children": [{"text": "a\U0001f600b"}]}]}, delivered
    )
    result = runner.dispatch("font-family", 1, 3, "monospace")
    assert result["runs"][0]["children"] == [
        {"text": "a"},
        {"tag": "span", "font": "monospace", "children": [{"text": "\U0001f600"}]},
        {"text": "b"},
    ]


def test_native_writer_operations_plain_text_root(_javascriptcore):
    delivered = []
    runner = make_runner({"text": "Hello"}, delivered)
    result = runner.dispatch("font-family", 1, 3, "Arial")
    assert result["runs"][0]["children"] == [
        {"text": "H"},
        {"tag": "span", "font": "Arial", "children": [{"text": "el"}]},
        {"text": "lo"},
    ]
    assert "text" not in result


def test_denial_and_stale_revision_do_not_deliver(_javascriptcore):
    delivered = []
    runner = make_runner(
        {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]},
        delivered,
        authorize=lambda *_: False,
    )
    assert runner.dispatch("align-left", 0, 4) is False
    assert delivered == []
    runner.revision = "stale"
    with pytest.raises(ValueError, match="stale"):
        runner.dispatch("align-left", 0, 4)


def test_stale_application_revision_is_rejected_before_dispatch(_javascriptcore):
    delivered = []
    app = app_record()
    runner = make_runner(
        {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]}, delivered, app=app
    )
    app["application"]["revision"] = "changed"
    with pytest.raises(ValueError, match="stale"):
        runner.dispatch("align-left", 0, 4)
    assert delivered == []


def test_authorize_and_owner_receive_detached_copies(_javascriptcore):
    seen_events = []
    delivered = []

    def authorize(event, revision):
        seen_events.append((deepcopy(event), revision))
        event["type"] = "align-right"
        event["value"] = "bogus"
        return True

    def owner(value):
        delivered.append(deepcopy(value))
        value["runs"][0]["children"][0]["text"] = "mutated"
        return True

    source = {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]}
    runner = WriterOperations(app_record(), source, owner, authorize=authorize)
    result = runner.dispatch("font-family", 0, 2, "Georgia")
    assert result["runs"][0]["children"][0]["font"] == "Georgia"
    assert seen_events[0][0] == {
        "type": "font-family",
        "start": 0,
        "end": 2,
        "value": "Georgia",
    }
    assert seen_events[0][1] == runner.revision
    assert delivered == [result]
    assert runner.data["runs"][0]["children"][0]["children"][0]["text"] == "ab"


def test_owner_denial_keeps_previous_data(_javascriptcore):
    runner = WriterOperations(
        app_record(),
        {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]},
        lambda value: False,
        authorize=lambda *_: True,
    )
    assert runner.dispatch("align-left", 0, 4) is False
    assert "align" not in runner.data["runs"][0]


@pytest.mark.parametrize(
    "operation,args",
    [
        ("bold", (0, 4)),
        ("underline", (0, 4)),
        ("insert-row", (0, 4)),
        ("font-family", (0, 2)),
        ("font-family", (0, 2, "Times")),
        ("font-size", (0, 2, "10px")),
        ("align-left", (-1, 2)),
        ("align-left", (0, 5)),
        ("align-left", (2, 1)),
        ("font-family", (2, 2, "Georgia")),
    ],
)
def test_invalid_operations_and_selections_raise(_javascriptcore, operation, args):
    runner = make_runner({"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]}, [])
    with pytest.raises(ValueError):
        runner.dispatch(operation, *args)


def test_callbacks_are_required(_javascriptcore):
    with pytest.raises(TypeError):
        WriterOperations(app_record(), {}, lambda value: True)
    with pytest.raises(TypeError):
        WriterOperations(app_record(), {}, "not-callable", authorize=lambda *_: True)
    with pytest.raises(TypeError):
        WriterOperations(app_record(), {}, lambda value: True, authorize="not-callable")


@pytest.mark.parametrize("backend", ["gtk4", "pyqt5"])
def test_buttons_wire_to_operation_dispatch(_javascriptcore, backend):
    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    if backend == "gtk4":
        gi = pytest.importorskip("gi")
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        button = Gtk.Button(label="Center")
        click = lambda: button.emit("clicked")
        selection = lambda: {"start": 0, "end": 4}
    else:
        Q = pytest.importorskip("PyQt5.QtWidgets")
        app = Q.QApplication.instance() or Q.QApplication([])
        button = Q.QPushButton("Center")
        click = button.click
        selection = lambda: (0, 4)
    delivered = []
    runner = make_runner(
        {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]}, delivered
    )
    wire_writer_buttons({"align-center": button}, runner, selection)
    click()
    assert delivered[-1]["runs"][0]["align"] == "center"
    assert runner.data["runs"][0]["align"] == "center"


@pytest.mark.parametrize("backend", ["gtk4", "pyqt5"])
def test_buttons_wire_font_value_selection(_javascriptcore, backend):
    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    if backend == "gtk4":
        gi = pytest.importorskip("gi")
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        button = Gtk.Button(label="Font family")
        click = lambda: button.emit("clicked")
        selection = lambda: (0, 2, "Georgia")
    else:
        Q = pytest.importorskip("PyQt5.QtWidgets")
        app = Q.QApplication.instance() or Q.QApplication([])
        button = Q.QPushButton("Font family")
        click = button.click
        selection = lambda: {"start": 0, "end": 2, "value": "Georgia"}
    delivered = []
    runner = make_runner(
        {"runs": [{"tag": "p", "children": [{"text": "abcd"}]}]}, delivered
    )
    wire_writer_buttons({"font-family": button}, runner, selection)
    click()
    assert delivered[-1]["runs"][0]["children"] == [
        {"tag": "span", "font": "Georgia", "children": [{"text": "ab"}]},
        {"text": "cd"},
    ]
