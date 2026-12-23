from ozma_sdk.program_cases import CaseLimitError, generate_cases

from test_program_transition import generate
from test_program_transfer import records as transfer_records


def test_cases_are_deterministic_and_include_rejections():
    records = generate("orders")
    cases = generate_cases(records)
    assert cases == generate_cases(records)
    assert any(not step["accepted"] for case in cases for step in case)
    assert any(
        step["control"] == "ship" and step["accepted"]
        for case in cases
        for step in case
    )
    assert all(1 <= len(case) <= 128 for case in cases)
    assert 1 <= len(cases) <= 64


def test_case_limits_are_explicit():
    # Many independent two-state commands force the bounded generator to fail,
    # rather than returning an incomplete prefix of the state-space traversal.
    from ozma_sdk.program_transition import SCHEMA
    from ozma_sdk.widget_intent import compile_tree

    keys = [f"step{i}" for i in range(7)]
    nodes = [
        dict(
            id="root",
            parent=None,
            role="window",
            label="root",
            visible=True,
            enabled=True,
        )
    ]
    nodes += [
        dict(id=k, parent="root", role="button", label=k, visible=True, enabled=True)
        for k in keys
    ]
    tasks = {
        k: dict(
            contract="x",
            operation=k,
            permissions=["x"],
            revision="1",
            confirmation=False,
        )
        for k in keys
    }
    records = compile_tree(
        "limit",
        nodes,
        tasks,
        transitions=dict(
            schema=SCHEMA,
            domains={f"d{i}": ["off", "on"] for i in range(7)},
            initial={f"d{i}": "off" for i in range(7)},
            forbidden=[],
            transitions={
                k: dict(when={f"d{i}": "off"}, set={f"d{i}": "on"}, invalidate=[])
                for i, k in enumerate(keys)
            },
        ),
    )
    try:
        generate_cases(records)
    except CaseLimitError as exc:
        assert "64 cases" in str(exc)
    else:
        raise AssertionError("expected an explicit case limit error")


def test_transfer_cases_are_finite_and_deterministic():
    from ozma_sdk.program_cases import generate_transfer_cases

    data = transfer_records()
    assert generate_transfer_cases(data) == generate_transfer_cases(data)
    assert len(generate_transfer_cases(data)) <= 64
