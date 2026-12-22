import json
import time
from pathlib import Path

import pytest
from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.delivery_intent import compose_workspace
from ozma_sdk.workspace_access import issue
from ozma_sdk.workspace_peer import WorkspacePeer
from test_document_composition import call, serve


def temperature_app():
    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    app = json.loads((examples / "temperature-conditions.json").read_text())[0]
    condition = app["bindings"][-1]
    condition["measure"]["statistic"] = "sustained-outside"
    return app, condition


def test_sustained_condition_declaration():
    app, condition = temperature_app()
    measure = condition["measure"]
    assert "range" in measure and "window" in measure

    for bad_range in (None, {}, {"lower": 1}, {"upper": 10}, {"lower": 10, "upper": 0}):
        with pytest.raises(ValueError):
            compose_workspace(
                {
                    **app,
                    "bindings": [
                        *app["bindings"][:-1],
                        {**condition, "measure": {**measure, "range": bad_range}},
                    ],
                }
            )

    for bad_window in (
        {"durationMs": 1000, "minSamples": 1, "maxGapMs": 500},
        {"durationMs": 1000, "minSamples": 1},
        {"durationMs": 1000, "minSamples": True},
        {"durationMs": 1000, "minSamples": 2},
        {"durationMs": 1000, "minSamples": 2, "maxGapMs": 0},
        {"durationMs": 1000, "minSamples": 2, "maxGapMs": True},
    ):
        with pytest.raises(ValueError):
            compose_workspace(
                {
                    **app,
                    "bindings": [
                        *app["bindings"][:-1],
                        {**condition, "measure": {**measure, "window": bad_window}},
                    ],
                }
            )

    with pytest.raises(ValueError):
        compose_workspace(
            {
                **app,
                "bindings": [
                    *app["bindings"][:-1],
                    {
                        **condition,
                        "measure": {k: v for k, v in measure.items() if k != "range"},
                    },
                ],
            }
        )


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(
    "value,limit,opposite",
    [("-20.01", "-20.00", "-15.99"), ("-15.99", "-16.00", "-20.01")],
)
def test_sustained_condition_ingestion(tmp_path, native, value, limit, opposite):
    app, condition = temperature_app()
    condition["measure"]["window"] = {
        "durationMs": 10000,
        "minSamples": 2,
        "maxGapMs": 7000,
    }
    root = tmp_path / "host"
    image = tmp_path / "conditions.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root,
        image,
        pin,
        [app["id"]],
        ["alice"],
        capabilities=["workspace", "document"],
    )

    with serve(root, native) as host:
        _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)

        def send(index, value):
            return call(
                host,
                "/observations",
                method="POST",
                body={
                    "publisher": condition["measure"]["publisher"],
                    "observedAtMs": stamp + index,
                    "quality": "good",
                    "value": value,
                },
                Authorization="Bearer " + token,
            )

        def reading():
            plan = call(
                host,
                "/plan?app=" + app["id"] + "&surface=overview",
                "alice",
            )
            return next(r for r in plan["readings"] if r["id"] == condition["id"])[
                "value"
            ]

        stamp = time.time_ns() // 1_000_000 - 5000
        assert reading() is None
        send(0, value)
        assert reading() is None
        send(3000, value)
        assert reading() is True
        send(4000, opposite)
        assert reading() is False
        send(4500, limit)
        assert reading() is False


def test_sustained_peer_rejects_boolean_substitutes(tmp_path, monkeypatch):
    app, condition = temperature_app()
    root = tmp_path / "host"
    image = tmp_path / "conditions.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    peer = WorkspacePeer(
        root,
        "https://owner.example.org",
        "alice",
        None,
        app["id"],
        "overview",
        condition["id"],
        token="a" * 43,
    )
    now = time.time_ns() // 1_000_000
    reading = dict(
        peer.offer,
        version=3,
        observedAtMs=now,
        firstObservedAtMs=now - 45000,
        sampleCount=3,
        expiresAtMs=now + 15000,
        quality="good",
    )

    def get(view, **kwargs):
        if view == "offers":
            return dict(
                schema="org.ozma.workspace-offers/1",
                workspace=app["id"],
                surface="overview",
                access="read",
                storage="transient",
                offers=[peer.offer],
            )
        return dict(cursor="1" * 64, readings=[reading])

    monkeypatch.setattr(peer, "_get", get)
    for value in [True, False, None]:
        reading["value"] = value
        assert peer.refresh()["value"] is value
    for value in [0, 1, "false", "true", "0", {}, []]:
        reading["value"] = value
        with pytest.raises(ValueError):
            peer.refresh()
        assert peer.cursor is None and peer.reading is None
    peer.close()
