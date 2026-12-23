from ozma_sdk.program_terminal import TerminalProgram
from ozma_sdk.widget_intent import compile_tree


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
