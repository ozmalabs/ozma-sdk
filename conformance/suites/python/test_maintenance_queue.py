"""Conformance tests for durable, fenced maintenance-response work."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.incidents import set_response
from ozma_sdk.maintenance import jobs, claim, finish, resolve
from ozma_sdk.observations import publish
from ozma_sdk.workspace_access import issue
from test_document_composition import call, serve


def maintenance_app():
    examples = Path(__file__).resolve().parents[3] / "examples/delivery"
    app = json.loads((examples / "temperature-queue.json").read_text())[0]
    binding = next(b for b in app["bindings"] if b["id"] == "excursion")
    binding["incident"]["retention"] = 2
    return app, binding


def setup(root, tmp_path, capacity=8):
    app, binding = maintenance_app()
    binding["incident"]["response"]["queue"]["capacity"] = capacity
    image = tmp_path / "queue.ozro"
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    scope = (root, "alice", app["id"], binding["id"])
    set_response(*scope, True)
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    return app, binding, pin, scope, token


def publish_cycle(root, binding, token, now, value="-14.00"):
    from contextlib import closing
    from ozma_sdk.delivery import connect

    with closing(connect(root)) as db:
        for age in (45000, 25000, 5000):
            publish(
                db,
                token,
                {
                    "publisher": binding["measure"]["publisher"],
                    "observedAtMs": now - age,
                    "quality": "good",
                    "value": value,
                },
            )
        publish(
            db,
            token,
            {
                "publisher": binding["measure"]["publisher"],
                "observedAtMs": now - 1000,
                "quality": "good",
                "value": "-18.00",
            },
        )


def test_jobs_survive_incident_eviction(tmp_path, monkeypatch):
    root = tmp_path / "host"
    _, binding, pin, scope, token = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    monkeypatch.setattr(time, "time_ns", lambda: now * 1_000_000)
    publish_cycle(root, binding, token, now)
    first = jobs(*scope)
    assert len(first) == 1
    assert first[0]["pin"] == pin and first[0]["state"] == "pending"
    first_id = first[0]["id"]
    for cycle in range(1, 4):
        now += 120000
        publish_cycle(root, binding, token, now)
    # The incident register is bounded; durable response work is not coupled to it.
    assert any(job["id"] == first_id for job in jobs(*scope))
    assert all(job["pin"] == pin for job in jobs(*scope))


def test_retry_delay_expiry_resolution_and_attempt_limit(tmp_path, monkeypatch):
    root = tmp_path / "host"
    _, binding, pin, scope, token = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    monkeypatch.setattr(time, "time_ns", lambda: now * 1_000_000)
    publish_cycle(root, binding, token, now)
    now = max(now, jobs(*scope)[0]["available"])
    job = claim(*scope)
    assert job and job["pin"] == pin and job["attempt"] == 1
    retried = finish(*scope, pin, job["id"], job["token"], "retry")
    assert retried["state"] == "pending"
    assert claim(*scope) is None
    now += 4999
    assert claim(*scope) is None
    now += 1
    old = job
    job = claim(*scope)
    assert job["attempt"] == 2
    with pytest.raises(ValueError):
        finish(*scope, pin, old["id"], old["token"], "completed")
    now += 30000
    assert claim(*scope) is None
    assert next(j for j in jobs(*scope) if j["id"] == job["id"])["state"] == "unknown"
    with pytest.raises(ValueError):
        finish(*scope, pin, job["id"], None, "completed")
    resolved = resolve(*scope, pin, job["id"], "retry")
    assert resolved["state"] == "pending"
    now += 5000
    job = claim(*scope)
    assert job["attempt"] == 3
    failed = finish(*scope, pin, job["id"], job["token"], "retry")
    assert failed["state"] == "failed"


def test_claim_fencing_permissions_and_concurrency(tmp_path):
    root = tmp_path / "host"
    _, binding, pin, scope, token = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    publish_cycle(root, binding, token, now)
    with ThreadPoolExecutor(max_workers=8) as pool:
        claimed = list(pool.map(lambda _: claim(*scope), range(8)))
    owners = [item for item in claimed if item is not None]
    assert len(owners) == 1
    job = owners[0]
    with pytest.raises(ValueError):
        finish(*scope, pin, job["id"], "stale-token", "completed")
    set_response(*scope, False)
    with pytest.raises(PermissionError):
        finish(*scope, pin, job["id"], job["token"], "completed")
    set_response(*scope, True)
    receipt = finish(*scope, pin, job["id"], job["token"], "completed")
    assert finish(*scope, pin, job["id"], job["token"], "completed") == receipt
    assert next(j for j in jobs(*scope) if j["id"] == job["id"])["state"] == "completed"
    set_response(*scope, False)
    assert jobs(*scope) == [receipt] and "token" not in receipt
    with pytest.raises(PermissionError):
        claim(*scope)


def test_overflow_preserves_pending(tmp_path, monkeypatch):
    from ozma_sdk.delivery import connect
    from ozma_sdk.incidents import latest
    from contextlib import closing

    root = tmp_path / "host"
    app, b, pin, scope, token = setup(root, tmp_path, 1)
    now = time.time_ns() // 1000000
    monkeypatch.setattr(time, "time_ns", lambda: now * 1000000)
    publish_cycle(root, b, token, now)
    now += 120000
    publish_cycle(root, b, token, now)
    with closing(connect(root)) as db:
        current = latest(db, ("alice", app["id"], pin, b["id"]))
        assert current["id"] == 7 and current["job"]["state"] == "full"
    first = claim(*scope)
    assert first["id"] == 3
    finish(*scope, pin, 3, first["token"], "completed")
    now += 120000
    publish_cycle(root, b, token, now)
    assert [j["id"] for j in jobs(*scope)] == [11]


@pytest.mark.parametrize("native", [False, True])
def test_queue_cursor(tmp_path, native):
    root = tmp_path / "host"
    app, b, pin, scope, token = setup(root, tmp_path)
    path = "/plan?app=freezer-queue&surface=overview&binding=excursion&view=readings&since="
    with serve(root, native) as host:
        now = time.time_ns() // 1000000
        for age in [45000, 25000, 5000]:
            call(
                host,
                "/observations",
                method="POST",
                body=dict(
                    publisher=b["measure"]["publisher"],
                    observedAtMs=now - age,
                    quality="good",
                    value="-15.00",
                ),
                Authorization="Bearer " + token,
            )

        def check(cursor, state):
            data = call(host, path + cursor, "alice")
            assert data["readings"][0]["incident"]["job"]["state"] == state
            assert "token" not in json.dumps(data)
            return data["cursor"]

        cursor = check("initial", "pending")
        lease = claim(*scope)
        cursor = check(cursor, "running")
        finish(*scope, pin, lease["id"], lease["token"], "completed")
        check(cursor, "completed")
    with serve(root, not native) as host:
        check("initial", "completed")


def test_queue_bounds():
    from ozma_sdk.delivery_intent import compose_workspace

    for key, value in [
        ("capacity", True),
        ("capacity", 257),
        ("leaseMs", 999),
        ("retryMs", 0),
        ("maxAttempts", 11),
        ("extra", 5),
    ]:
        app, b = maintenance_app()
        b["incident"]["response"]["queue"][key] = value
        with pytest.raises(ValueError):
            compose_workspace(app)
