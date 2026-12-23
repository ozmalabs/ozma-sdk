from ozma_sdk.program_terminal import TerminalEditor, TerminalProgram
from ozma_sdk.widget_intent import compile_tree
from ozma_sdk.widget_edit import propose_edit


def records(label="Save\x1b[31m"):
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
            label=label,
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


def test_terminal_render_and_authorized_confirmed_dispatch():
    seen = []
    program = TerminalProgram(
        records(),
        authorize=lambda r: True,
        confirm=lambda r: True,
        dispatch=lambda r: seen.append(r) or True,
    )
    text = program.render()
    assert "id=save" in text and "\x1b" not in text
    assert program.invoke("save") is True
    request = seen[0]
    assert request["appId"] == "editor"
    assert request["control"] == "save" and request["target"] == "invoke.save"
    assert request["revision"] == program.records["application"]["revision"]
    assert request["task"]["confirmation"] is True and request["arguments"] == {}


def test_terminal_requires_policy_and_rejects_old_or_hidden_controls():
    p = TerminalProgram(records())
    p.render()
    assert p.invoke("save") is False
    p.set_state({"ready": True})
    assert p.invoke("save") is False
    assert p.invoke("save\x1b") is False


def test_terminal_is_bounded_and_paginated():
    p = TerminalProgram(records())
    out = p.render(width=12, height=2, page=0)
    assert len(out.splitlines()) <= 2
    assert all(len(line) <= 12 for line in out.splitlines())
    assert len(out) == 0 or "\n" in out  # bounded even when the page footer is clipped


def test_editor_table_edit_requires_commit_and_updates_detached_model():
    model = {"type": "table", "revision": 3, "columns": ["Name"], "rows": [["Ada"]]}
    editor = TerminalEditor(model)
    assert "[0,0]: Ada" in editor.render()
    assert editor.edit(1, "Grace") is False
    editor = TerminalEditor(
        model, commit=lambda p: propose_edit(model, p, lambda _: True)
    )
    editor.render()
    changed = editor.edit(1, "Grace")
    assert changed["rows"] == [["Grace"]] and changed["revision"] == 4
    assert model["rows"] == [["Ada"]]
    assert editor.edit(1, "stale") is False


def test_editor_tree_document_and_terminal_safety_bounds():
    tree = {
        "type": "tree",
        "revision": 0,
        "nodes": [{"id": "root", "label": "Root\x1b[31m", "children": []}],
    }
    editor = TerminalEditor(
        tree, commit=lambda p: propose_edit(tree, p, lambda _: True)
    )
    assert "\x1b" not in editor.render(width=12, height=1)
    edited = editor.edit(0, "New")
    assert edited["nodes"][0]["label"] == "New"
    doc = {
        "type": "document",
        "revision": 0,
        "paragraphs": [[{"text": "Hello", "bold": True}]],
    }
    editor = TerminalEditor(doc, commit=lambda p: propose_edit(doc, p, lambda _: True))
    editor.render()
    edited = editor.edit(0, "World")
    assert edited["paragraphs"][0][0] == {
        "text": "World",
        "bold": True,
        "italic": False,
    }
    assert len(editor.render(width=4, height=1).splitlines()[0]) <= 4
