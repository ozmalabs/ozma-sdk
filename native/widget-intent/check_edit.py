"""Check that both native editors submit identical, applicable proposals."""

import json
from pathlib import Path
import subprocess
import sys
from ozma_sdk.widget_edit import propose_edit

out = Path(sys.argv[1]).resolve()
for key, model in [
    ("cell-0-0", dict(type="table", columns=["<b>Literal</b>"], rows=[["old"]])),
    (
        "tree-1",
        dict(
            type="tree",
            nodes=[
                dict(
                    id="root",
                    label="Root",
                    children=[dict(id="child", label="old", children=[])],
                )
            ],
        ),
    ),
    (
        "run-0-0",
        dict(type="document", paragraphs=[[dict(text="old", bold=True, italic=True)]]),
    ),
]:
    model["revision"] = 1234567890123
    gtk, qt = [
        json.loads(
            subprocess.check_output([out / name, json.dumps(model), key], timeout=12)
        )
        for name in ["gtk-edit", "qt-edit"]
    ]
    assert gtk == qt
    result = propose_edit(model, gtk, lambda request: True)
    assert result["revision"] == model["revision"] + 1 and "Changed β" in json.dumps(
        result, ensure_ascii=False
    )
    if key.startswith("run"):
        assert result["paragraphs"][0][0] == dict(
            text="Changed β", bold=True, italic=True
        )
