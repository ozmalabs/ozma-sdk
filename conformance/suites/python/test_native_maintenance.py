"""Native maintenance CLI conformance with the Python maintenance API."""

import json
import os
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozma_sdk.incidents import set_response
from ozma_sdk.maintenance import jobs, claim, finish
from test_maintenance_queue import publish_cycle, setup


@pytest.fixture
def native_delivery():
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        pytest.skip("OZMA_NATIVE_DELIVERY must name an executable")
    return binary


def invoke(binary, root, operation, pin=None, job_id=None, outcome=None, token=None):
    command = [
        binary,
        "maintenance",
        "--root",
        str(root),
        "--principal",
        "alice",
        "--workspace",
        "freezer-queue",
        "--binding",
        "excursion",
        operation,
    ]
    if pin is not None:
        command.append(str(pin))
    if job_id is not None:
        command.append(str(job_id))
    if outcome is not None:
        command.append(outcome)
    result = subprocess.run(
        command,
        input=None if token is None else (token + "\n").encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def test_native_maintenance_cross_host_and_permissions(native_delivery, tmp_path):
    root = tmp_path / "owner"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    publish_cycle(root, binding, publisher, now)
    pending = invoke(native_delivery, root, "jobs")
    assert pending == jobs(*scope)
    assert pending[0]["state"] == "pending"

    # Two native clients contend for the same durable job; exactly one leases it.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: invoke(native_delivery, root, "claim"), range(2))
        )
    leases = [item for item in results if item is not None]
    assert len(leases) == 1
    lease = leases[0]
    assert lease["pin"] == pin and lease["attempt"] == 1
    with pytest.raises(subprocess.CalledProcessError):
        invoke(
            native_delivery,
            root,
            "finish",
            pin,
            lease["id"],
            "completed",
            "stale-token",
        )

    # The same package and job ID on a different owner must not accept this token.
    other = tmp_path / "worker" / "host"
    other.parent.mkdir()
    _, b, other_pin, other_scope, pub = setup(other, other.parent)
    publish_cycle(other, b, pub, now)
    other_lease = claim(*other_scope)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(
            native_delivery,
            other,
            "finish",
            other_pin,
            other_lease["id"],
            "completed",
            lease["token"],
        )
    done = finish(*scope, pin, lease["id"], lease["token"], "completed")
    assert done == invoke(
        native_delivery, root, "finish", pin, lease["id"], "completed", lease["token"]
    )
    receipt = invoke(
        native_delivery,
        other,
        "finish",
        other_pin,
        other_lease["id"],
        "completed",
        other_lease["token"],
    )
    assert receipt == finish(
        *other_scope, other_pin, other_lease["id"], other_lease["token"], "completed"
    )
    assert receipt["state"] == "completed" and "token" not in receipt

    # The grant is checked at mutation time, including completion.
    next_root = tmp_path / "revoked" / "host"
    next_root.parent.mkdir()
    _, b, next_pin, next_scope, next_publisher = setup(next_root, next_root.parent)
    publish_cycle(next_root, b, next_publisher, now)
    next_lease = invoke(native_delivery, next_root, "claim")
    set_response(*next_scope, False)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(
            native_delivery,
            next_root,
            "finish",
            next_pin,
            next_lease["id"],
            "completed",
            next_lease["token"],
        )


def test_native_maintenance_retry_and_expiry(native_delivery, tmp_path):
    root = tmp_path / "host"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    publish_cycle(root, binding, publisher, now)
    job = invoke(native_delivery, root, "claim")
    assert job["attempt"] == 1
    retried = invoke(
        native_delivery, root, "finish", pin, job["id"], "retry", job["token"]
    )
    assert retried["state"] == "pending"
    assert invoke(native_delivery, root, "claim") is None
    with sqlite3.connect(root / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET available=0")
    second = invoke(native_delivery, root, "claim")
    assert second["attempt"] == 2
    with sqlite3.connect(root / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET deadline=0 WHERE id=?", (second["id"],))
    with pytest.raises(subprocess.CalledProcessError):
        invoke(
            native_delivery,
            root,
            "finish",
            pin,
            second["id"],
            "completed",
            second["token"],
        )
    with sqlite3.connect(root / "host.sqlite") as db:
        assert db.execute(
            "SELECT state,token,deadline FROM maintenance_jobs"
        ).fetchone() == ("unknown", None, None)
    assert invoke(native_delivery, root, "jobs")[0]["state"] == "unknown"
    assert invoke(native_delivery, root, "claim") is None
    assert (
        invoke(native_delivery, root, "resolve", pin, second["id"], "retry")["state"]
        == "pending"
    )
    with sqlite3.connect(root / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET available=0")
    third = claim(*scope)
    assert (
        invoke(
            native_delivery, root, "finish", pin, third["id"], "retry", third["token"]
        )["state"]
        == "failed"
    )


def test_native_worker_invalid_inputs(native_delivery, tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, tmp_path, "jobs")
    assert not (tmp_path / "host.sqlite").exists()
    root = tmp_path / "owner"
    _, b, pin, scope, pub = setup(root, tmp_path)
    publish_cycle(root, b, pub, time.time_ns() // 1000000)
    for args in [
        ("claim", pin, 3),
        ("resolve", pin, 3, "completed"),
        ("finish", pin, 3, "completed", "x" * 129),
    ]:
        with pytest.raises(subprocess.CalledProcessError):
            invoke(native_delivery, root, *args)
    assert jobs(*scope)[0]["state"] == "pending"


def test_mixed_workers_complete_each_job_once(native_delivery, tmp_path, monkeypatch):
    root = tmp_path / "owner"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    with monkeypatch.context() as clock:
        clock.setattr(time, "time_ns", lambda: now * 1_000_000)
        for _ in range(8):
            publish_cycle(root, binding, publisher, now)
            now += 120000

    def work(index):
        native = index % 2 == 0
        lease = invoke(native_delivery, root, "claim") if native else claim(*scope)
        if lease is None:
            return None
        ident = lease["id"]
        if native:
            receipt = finish(*scope, pin, ident, lease["token"], "completed")
        else:
            receipt = invoke(
                native_delivery, root, "finish", pin, ident, "completed", lease["token"]
            )
        assert receipt["attempt"] == 1 and receipt["state"] == "completed"
        return ident

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(work, range(12)))
    assert results.count(None) == 4
    assert set(results) - {None} == set(range(3, 32, 4))
    assert jobs(*scope) == invoke(native_delivery, root, "jobs")
