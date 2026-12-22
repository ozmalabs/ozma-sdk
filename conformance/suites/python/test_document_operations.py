from copy import deepcopy

import pytest

from ozma_sdk.delivery_intent import DOCUMENTS, OPERATIONS, records, verify


@pytest.mark.parametrize("kind", sorted(DOCUMENTS))
@pytest.mark.parametrize("edition", [2, 3])
def test_operations_are_bound_to_unique_controls_and_tasks(kind, edition):
    app = {"id": kind, "kind": kind, "title": kind.title()}
    app.update(records(app, operations="v2" if edition == 2 else True))

    profile = app["intent"]["extensions"][OPERATIONS]
    assert profile["edition"] == edition
    operation_ids = [operation["id"] for operation in profile["operations"]]
    assert len(operation_ids) == len(set(operation_ids))

    controls = {control["id"]: control for control in app["intent"]["controls"]}
    task_records = {task["id"]: task for task in app["intent"]["tasks"]}
    for operation in profile["operations"]:
        control_id = operation["id"]
        task_id = controls[control_id]["target"]
        assert task_id == f"surface.{control_id}"
        assert task_records[task_id]["application_task"] == task_id
        assert (
            app["application"]["tasks"][task_id]["operation"] == operation["operation"]
        )
        assert sum(c["target"] == task_id for c in controls.values()) == 1
        assert sum(t["application_task"] == task_id for t in task_records.values()) == 1
    assert verify(app)


def test_edition_two_rejects_substitution_and_forged_delete_confirmation():
    app = {"id": "slides", "kind": "slides", "title": "Slides"}
    app.update(records(app))

    broken = deepcopy(app)
    broken["application"]["tasks"]["surface.remove"]["operation"] = "duplicate-slide"
    with pytest.raises(ValueError):
        verify(broken)

    broken = deepcopy(app)
    broken["application"]["tasks"]["surface.remove"]["confirmation"] = False
    with pytest.raises(ValueError):
        verify(broken)


@pytest.mark.parametrize("kind", sorted(DOCUMENTS))
def test_edition_two_rejects_downgrade(kind):
    app = {"id": kind, "kind": kind, "title": kind.title()}
    app.update(records(app))
    app["intent"]["extensions"][OPERATIONS]["edition"] = 1
    with pytest.raises(ValueError):
        verify(app)


@pytest.mark.parametrize("kind", sorted(DOCUMENTS))
def test_legacy_v1_operations_remain_verifiable(kind):
    app = {"id": kind, "kind": kind, "title": kind.title()}
    app.update(records(app, operations="v1"))
    profile = app["intent"]["extensions"][OPERATIONS]
    assert "edition" not in profile
    assert verify(app)
