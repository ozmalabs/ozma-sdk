import pytest

from ozma_sdk.program_intent import plan
from ozma_sdk.widget_intent import compile_tree


def records(rules=None):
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
        dict(
            id="close",
            parent="grp",
            role="button",
            label="Close",
            visible=True,
            enabled=True,
        ),
    ]
    return compile_tree(
        "editor",
        nodes,
        {
            key: dict(
                contract="org.example.task",
                revision="1",
                operation=key,
                permissions=[],
                confirmation=False,
            )
            for key in ["save", "close"]
        },
        command_rules=rules,
    )


def test_bound_plan_stream_and_gate():
    from copy import deepcopy
    from ozma_sdk.widget_intent import validate_records
    from ozma_sdk.widget_stream import Observer, apply, authorized_dispatch
    from ozma_sdk.program_intent import PROFILE

    rules = {
        "save": {"domain": "Records", "shortcut": "s"},
        "close": {"requires": ["save"]},
    }
    data = records(rules)
    assert data["application"]["revision"] != records()["application"]["revision"]
    frames = []
    observer = Observer(lambda: data, frames.append)
    observer.tick()
    assert apply(None, frames[0]) == data
    assert (
        plan(data)[0]["label"] == "Records" and not plan(data)[0]["items"][1]["enabled"]
    )
    tampered = deepcopy(data)
    tampered["intent"]["extensions"][PROFILE]["conditions"]["close"]["when"] = {}
    with pytest.raises(ValueError):
        validate_records(tampered)
    with pytest.raises(ValueError):
        plan(data, rules={})
    with pytest.raises(ValueError):
        records({"close": {"requires": ["save"]}, "save": {"requires": ["close"]}})
    facts = {}
    invoke = authorized_dispatch(
        data,
        lambda: data["application"]["revision"],
        lambda *_: True,
        lambda *_: True,
        lambda rev, target, v: target,
        facts=lambda: facts,
    )
    with pytest.raises(PermissionError):
        invoke("close", None)
    facts["completed.save"] = True
    assert invoke("close", None) == "invoke.close"


def test_invisible_groups_are_removed():
    assert (
        plan(
            records(),
            rules={
                key: {"visible_when": {"selected": True}} for key in ["save", "close"]
            },
        )
        == []
    )


def test_groups_defaults_and_conditions():
    result = plan(
        records(),
        rules={"close": {"shortcut": "c", "when": {"ready": True}}},
        state={"ready": False},
    )
    assert result == [
        {
            "id": "grp",
            "label": "File",
            "items": [
                {"id": "save", "primary": True, "shortcut": None, "enabled": True},
                {"id": "close", "primary": False, "shortcut": "c", "enabled": False},
            ],
        }
    ]


def test_strict_rules_and_shortcuts():
    with pytest.raises(ValueError):
        plan(records(), rules={"missing": {}})
    with pytest.raises(ValueError):
        plan(records(), rules={"save": {"shortcut": "Save"}})
    with pytest.raises(ValueError):
        plan(records(), rules={"save": {"when": {"ready": 1}}})
    with pytest.raises(ValueError):
        plan(records(), rules={"save": {"shortcut": "s"}, "close": {"shortcut": "s"}})
