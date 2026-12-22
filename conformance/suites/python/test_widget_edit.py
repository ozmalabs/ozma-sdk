import os
import subprocess
import sys

import pytest

from ozma_sdk.widget_edit import propose_edit


def test_authorized_version_bound_table_edit():
    model = {"type": "table", "revision": 3, "columns": ["A"], "rows": [["old"]]}
    requests = []
    result = propose_edit(
        model,
        {
            "revision": 3,
            "op": "cell",
            "row": 0,
            "column": 0,
            "before": "old",
            "value": "new",
        },
        lambda req: requests.append(req) or True,
    )
    assert result["rows"] == [["new"]] and result["revision"] == 4
    assert model["rows"] == [["old"]] and requests[0]["delta"]
    with pytest.raises(ValueError):
        propose_edit(
            result,
            {
                "revision": 3,
                "op": "cell",
                "row": 0,
                "column": 0,
                "before": "new",
                "value": "x",
            },
            lambda _: True,
        )
    with pytest.raises(PermissionError):
        propose_edit(
            model,
            {
                "revision": 3,
                "op": "cell",
                "row": 0,
                "column": 0,
                "before": "old",
                "value": "new",
            },
            lambda _: False,
        )


def test_tree_cycle_document_literal_and_unsupported():
    tree = {
        "type": "tree",
        "revision": 1,
        "nodes": [
            {
                "id": "a",
                "label": "A",
                "children": [{"id": "b", "label": "B", "children": []}],
            }
        ],
    }
    with pytest.raises(ValueError):
        propose_edit(
            tree,
            {"revision": 1, "op": "move", "id": "a", "parent_id": "b", "before": None},
            lambda _: True,
        )
    doc = {"type": "document", "revision": 0, "paragraphs": [[{"text": "x"}]]}
    changed = propose_edit(
        doc,
        {
            "revision": 0,
            "op": "replace_run",
            "paragraph": 0,
            "run": 0,
            "before": {"text": "x", "bold": False, "italic": False},
            "value": {"text": "<b>literal</b>"},
        },
        lambda _: True,
    )
    assert changed["paragraphs"][0][0]["text"] == "<b>literal</b>"
    with pytest.raises(ValueError):
        propose_edit(doc, {"revision": 0, "op": "delete"}, lambda _: True)


@pytest.mark.parametrize("toolkit", ["gtk", "qt"])
def test_editable_table_commit_under_xvfb(toolkit):
    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    pytest.importorskip("gi" if toolkit == "gtk" else "PyQt5")
    code = """from ozma_sdk.widget_edit import editable_table
m={"type":"table","revision":4,"columns":["A"],"rows":[["old"]]}; calls=[]
w=editable_table(m, %r, calls.append)
assert not calls
if %r == "qt":
 w.setCurrentCell(0,0); w.item(0,0).setText("new"); w.commit_edit()
else:
 w.entries[0][0].set_text("new"); w.get_last_child().emit("clicked")
assert calls and calls[0]["value"] == "new"
""" % (toolkit, toolkit)
    env = os.environ.copy()
    env.update(GTK_A11Y="none", QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, timeout=20
    )
    assert result.returncode == 0, result.stderr.decode()
