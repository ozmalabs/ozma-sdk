import json
import time
import sqlite3
from pathlib import Path

import pytest
from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.incidents import set_ack
from ozma_sdk.workspace_access import issue
from test_document_composition import call, serve


def incident_app():
    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    app = json.loads((examples / "temperature-incidents.json").read_text())[0]
    return app, next(b for b in app["bindings"] if b["id"] == "excursion")


def test_incident_policy_is_pinned():
    from ozma_sdk.delivery_intent import compose_workspace

    app, b = incident_app()
    compiled, _ = compose_workspace(app)
    assert compiled["composition"]["bindings"][-1]["incident"] == b["incident"]
    for bad in [
        dict(retention=True),
        dict(retention=0),
        dict(retention=65),
        dict(trigger="read"),
        dict(acknowledgement="automatic"),
        dict(extra=True),
    ]:
        with pytest.raises(ValueError):
            compose_workspace(
                dict(
                    app,
                    bindings=[
                        *app["bindings"][:-1],
                        dict(b, incident=dict(b["incident"], **bad)),
                    ],
                )
            )
    app["bindings"][1]["incident"] = b["incident"]
    with pytest.raises(ValueError):
        compose_workspace(app)


def test_incident_recurrence_and_retention(tmp_path, monkeypatch):
    from ozma_sdk.delivery import connect
    from ozma_sdk.observations import publish, PublicationError
    from ozma_sdk.incidents import acknowledge, latest
    from contextlib import closing

    app, b = incident_app()
    b["incident"]["retention"] = 2
    root = tmp_path / "host"
    image = tmp_path / "incidents.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    set_ack(root, "alice", app["id"], b["id"], True)
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    key = ("alice", app["id"], pin, b["id"])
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

        for cycle in range(3):
            now = start + cycle * 120000
            send(45000, "-14.00")
            send(25000, "-14.00")
            if cycle == 0:
                db.execute(
                    "CREATE TEMP TRIGGER block_open BEFORE INSERT ON incidents BEGIN SELECT RAISE(ABORT,'blocked'); END"
                )
                with pytest.raises(sqlite3.IntegrityError):
                    send(5000, "-14.00")
                db.rollback()
                assert db.execute("SELECT version FROM observations").fetchone() == (2,)
                db.execute("DROP TRIGGER block_open")
            send(5000, "-14.00")
            opened = latest(db, key)
            assert opened["status"] == "open" and opened["acknowledged"] is False
            payload = dict(
                principal="alice",
                workspace=app["id"],
                pin=pin,
                binding=b["id"],
                id=opened["id"],
            )
            if cycle:
                with pytest.raises(PublicationError, match="409"):
                    acknowledge(db, "alice", previous)
                db.rollback()
            previous = payload
            assert acknowledge(db, "alice", payload)["status"] == "open"
            now += 90000
            send(45000, "-18.00")
            assert latest(db, key)["status"] == "open"  # unknown does not clear
            send(25000, "-18.00")
            send(5000, "-18.00")
            assert latest(db, key)["status"] == "recovered"
            start += 90000
        assert db.execute("SELECT id FROM incidents ORDER BY id").fetchall() == [
            (9,),
            (15,),
        ]


@pytest.mark.parametrize("native", [False, True])
def test_publication_incident_lifecycle(tmp_path, native):
    app, binding = incident_app()
    root = tmp_path / "host"
    image = tmp_path / "incidents.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    set_ack(root, "alice", app["id"], binding["id"], True)

    with serve(root, native) as host:
        _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)

        def send(age, value, expected=200):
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
                expected=expected,
            )

        def row():
            plan = call(host, "/plan?app=" + app["id"] + "&surface=overview", "alice")
            return next(r for r in plan["readings"] if r["id"] == binding["id"])

        stamp = time.time_ns() // 1_000_000
        assert "incident" not in row()
        send(45000, "-20.01")
        send(25000, "-20.01")
        opened = send(5000, "-20.01")
        incident = row()["incident"]
        assert incident["status"] == "open" and incident["id"] == opened["version"]
        assert incident["acknowledged"] is False and incident["canAcknowledge"] is True
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute("SELECT count(*) FROM incidents").fetchone() == (1,)
        send(4000, None, 400)
        assert row()["incident"]["id"] == incident["id"]
        send(3000, "-20.01")
        assert row()["incident"]["id"] == incident["id"]
        recovered = send(1000, "-18.00")
        assert row()["incident"]["status"] == "recovered"
        assert row()["incident"]["recoveredVersion"] == recovered["version"]

        payload = {
            "workspace": app["id"],
            "binding": binding["id"],
            "pin": pin,
            "id": incident["id"],
            "principal": "alice",
        }
        path = "/plan?app=freezer-incidents&surface=overview&binding=excursion&view=readings&since="
        _, reader = issue(root, "alice", app["id"], "overview", "excursion", 120)
        delegated = call(host, path + "initial", Authorization="Bearer " + reader)
        assert "incident" not in delegated["readings"][0]
        for credential in [reader, token]:
            call(
                host,
                "/incidents/ack",
                method="POST",
                body=payload,
                expected=403,
                Authorization="Bearer " + credential,
            )
        before = call(host, path + "initial", "alice")
        ack = call(host, "/incidents/ack", "alice", "POST", payload)
        after = call(host, path + before["cursor"], "alice")
        assert after["readings"][0]["incident"] == ack
        assert (
            call(
                host,
                path + delegated["cursor"],
                expected=204,
                Authorization="Bearer " + reader,
            )
            == b""
        )
        assert ack["acknowledged"] is True
        assert call(host, "/incidents/ack", "alice", "POST", payload) == ack
        stale = {**payload, "id": incident["id"] + 100}
        call(host, "/incidents/ack", "alice", "POST", stale, expected=409)
        call(host, "/incidents/ack", "bob", "POST", payload, expected=403)
        call(
            host,
            "/incidents/ack",
            "alice",
            "POST",
            dict(payload, pin="0" * 64),
            expected=403,
        )

    # The operator grant and incident history survive changing host implementation.
    with serve(root, not native) as host:
        plan = call(host, "/plan?app=" + app["id"] + "&surface=overview", "alice")
        reading = next(r for r in plan["readings"] if r["id"] == binding["id"])
        assert reading["incident"]["status"] == "recovered"
        assert reading["incident"]["acknowledged"] is True

    set_ack(root, "alice", app["id"], binding["id"], False)
    with serve(root, native) as host:
        reading = next(
            r
            for r in call(
                host, "/plan?app=" + app["id"] + "&surface=overview", "alice"
            )["readings"]
            if r["id"] == binding["id"]
        )
        assert reading["incident"]["canAcknowledge"] is False
        call(host, "/incidents/ack", "alice", "POST", payload, expected=403)
