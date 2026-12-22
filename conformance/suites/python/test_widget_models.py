import pytest

from ozma_sdk.widget_models import render_model, validate_model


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
