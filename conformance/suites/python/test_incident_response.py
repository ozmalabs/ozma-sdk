import json
import time
from pathlib import Path

import pytest
from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.incidents import set_response, requests, set_ack
from ozma_sdk.observations import publish
from ozma_sdk.workspace_access import issue
from test_document_composition import call, serve


def maintenance_app():
    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    app = json.loads((examples / "temperature-maintenance.json").read_text())[0]
    return app, next(b for b in app["bindings"] if b["id"] == "excursion")


def test_response_contract():
    from ozma_sdk.delivery_intent import compose_workspace

    app, b = maintenance_app()
    policy = b["incident"]
    response = policy["response"]
    assert (
        compose_workspace(app)[0]["composition"]["bindings"][-1]["incident"] == policy
    )
    for bad in [
        None,
        {},
        dict(response, on="recover"),
        dict(response, operation="repair"),
        dict(response, provider="external"),
        dict(response, url="https://example.org"),
    ]:
        policy["response"] = bad
        with pytest.raises(ValueError):
            compose_workspace(app)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_incident_maintenance_response_is_pinned_receipt(tmp_path, native, enabled):
    app, binding = maintenance_app()
    root = tmp_path / "host"
    image = tmp_path / "maintenance.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    scope = (root, "alice", app["id"], binding["id"])
    set_ack(*scope, True)
    set_response(*scope, True)
    if not enabled:
        set_response(*scope, False)

    with serve(root, native) as host:
        _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
        stamp = time.time_ns() // 1_000_000

        def send(age, value):
            return call(
                host,
                "/observations",
                method="POST",
                body={
                    "publisher": binding["measure"]["publisher"],
                    "observedAtMs": stamp - age,
                    "quality": "good",
                    "value": value,
                },
                Authorization="Bearer " + token,
            )

        def reading():
            plan = call(host, "/plan?app=" + app["id"] + "&surface=overview", "alice")
            return next(r for r in plan["readings"] if r["id"] == binding["id"])

        send(45000, "-20.01")
        send(25000, "-20.01")
        opened = send(5000, "-20.01")
        maintenance = reading()["incident"]["maintenance"]
        if enabled:
            assert (
                maintenance["status"] == "requested"
                and maintenance["id"] == opened["version"]
            )
            assert stamp <= maintenance["requestedAtMs"] <= time.time_ns() // 1000000
        else:
            assert maintenance == {"status": "withheld"}
        set_response(*scope, not enabled)

        # Repeated abnormal observations retain the original request receipt.
        send(4000, "-20.01")
        assert reading()["incident"]["maintenance"] == maintenance

        # A recovery closes the incident but does not rewrite its response receipt.
        send(1000, "-18.00")
        assert reading()["incident"]["status"] == "recovered"
        assert reading()["incident"]["maintenance"] == maintenance
        ack = call(
            host,
            "/incidents/ack",
            "alice",
            "POST",
            dict(
                principal="alice",
                workspace=app["id"],
                pin=pin,
                binding="excursion",
                id=opened["version"],
            ),
        )
        assert ack["maintenance"] == maintenance

        # Delegated readers do not receive incident or maintenance information.
        _, reader = issue(root, "alice", app["id"], "overview", "excursion", 120)
        delegated = call(
            host,
            "/plan?app="
            + app["id"]
            + "&surface=overview&binding=excursion&view=readings&since=initial",
            Authorization="Bearer " + reader,
        )
        assert delegated["readings"] and all(
            "incident" not in row and "maintenance" not in row
            for row in delegated["readings"]
        )
    with serve(root, not native) as host:
        assert reading()["incident"]["maintenance"] == maintenance
        assert len(requests(*scope)) == int(enabled)


def test_register_atomicity_and_retention(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from ozma_sdk.delivery import connect

    app, b = maintenance_app()
    b["incident"]["retention"] = 2
    root = tmp_path / "host"
    image = tmp_path / "app.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    scope = (root, "alice", app["id"], "excursion")
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    start = time.time_ns() // 1000000
    monkeypatch.setattr(time, "time_ns", lambda: now * 1000000)
    with closing(connect(root)) as db:

        def send(age, value):
            publish(
                db,
                token,
                dict(
                    publisher="freezer-3-probe",
                    observedAtMs=now - age,
                    quality="good",
                    value=value,
                ),
            )

        for cycle in range(4):
            now = start + cycle * 120000
            set_response(*scope, cycle != 1)
            send(45000, "-14.00")
            send(25000, "-14.00")
            if not cycle:
                db.execute(
                    "CREATE TEMP TRIGGER stop_request BEFORE INSERT ON maintenance_register BEGIN SELECT RAISE(ABORT,'blocked'); END"
                )
                with pytest.raises(sqlite3.IntegrityError):
                    send(5000, "-14.00")
                db.rollback()
                assert db.execute("SELECT version FROM observations").fetchone() == (2,)
                assert not db.execute("SELECT 1 FROM incidents").fetchone()
                db.execute("DROP TRIGGER stop_request")
            send(5000, "-14.00")
            send(1000, "-18.00")
            assert [r["id"] for r in requests(*scope)] == [[3], [3], [11], [15, 11]][
                cycle
            ]
        assert db.execute("SELECT count(*) FROM maintenance_register").fetchone() == (
            2,
        )
        db.execute("DELETE FROM grants WHERE name='alice' AND app=?", (app["id"],))
        db.commit()
        assert (
            requests(*scope) == []
            and not db.execute("SELECT 1 FROM incident_response_grants").fetchone()
        )
