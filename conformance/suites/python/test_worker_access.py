"""Conformance tests for scoped maintenance-worker credentials."""

import time

import pytest
from ozma_sdk.worker_access import issue, revoke
from ozma_sdk.incidents import set_response
from ozma_sdk.maintenance import finish
import os
import subprocess
from test_native_maintenance import invoke
import sqlite3
from test_document_composition import call, serve
from test_maintenance_queue import publish_cycle, setup


def _worker(root, scope, worker="worker-1"):
    # Worker credentials are scoped to the same queue scope used by maintenance.
    return issue(*scope, worker=worker, ttl=120)


def _claim(host, secret, expected=200):
    return call(
        host,
        "/maintenance/claim",
        method="POST",
        body={},
        expected=expected,
        Authorization="Bearer " + secret,
    )


def _finish(host, secret, lease, outcome="completed", expected=200):
    return call(
        host,
        "/maintenance/finish",
        method="POST",
        body={
            "pin": lease["pin"],
            "id": lease["id"],
            "token": lease["token"],
            "outcome": outcome,
        },
        expected=expected,
        Authorization="Bearer " + secret,
    )


@pytest.mark.parametrize("native", [False, True])
def test_worker_claim_finish_restart_and_fencing(tmp_path, native):
    root = tmp_path / "host"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    now = time.time_ns() // 1_000_000
    publish_cycle(root, binding, publisher, now)
    handle, secret = _worker(root, scope)

    with serve(root, native) as host:
        lease = _claim(host, secret)
        assert {"id", "pin", "token", "deadline", "attempt", "worker"} <= lease.keys()
        assert lease["pin"] == pin and lease["worker"] == "worker-1"
        # The credential cannot be used as a publisher or a user credential.
        call(
            host,
            "/observations",
            method="POST",
            body={},
            expected=403,
            Authorization="Bearer " + secret,
        )
        _finish(host, secret, dict(lease, pin="wrong"), expected=409)
        stale = dict(lease, token="stale")
        _finish(host, secret, stale, expected=409)
        assert _claim(host, secret, expected=204) == b""

    # State and fencing survive a host implementation/process restart.
    with serve(root, not native) as host:
        assert _claim(host, secret, expected=204) == b""
        receipt = _finish(host, secret, lease)
        assert (
            receipt["worker"] == "worker-1"
            and receipt["state"] == "completed"
            and "token" not in receipt
        )
        assert _finish(host, secret, lease) == receipt
        _finish(host, secret, lease, "retry", 409)


@pytest.mark.parametrize("native", [False, True])
def test_worker_isolation_rotation_revocation_and_scope_validation(tmp_path, native):
    root = tmp_path / "host"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    publish_cycle(root, binding, publisher, time.time_ns() // 1_000_000)
    handle, first = _worker(root, scope)
    second_handle, second = _worker(root, scope, "worker-2")
    assert second_handle != handle

    with serve(root, native) as host:
        # Worker identity does not authorize reading plans or acknowledging a
        # user's document state; only the maintenance worker routes accept it.
        call(
            host,
            "/plan?app=freezer-queue&surface=overview",
            expected=403,
            Authorization="Bearer " + first,
        )
        call(
            host,
            "/incidents/ack",
            method="POST",
            body={},
            expected=403,
            Authorization="Bearer " + first,
        )
        _claim(host, publisher, 403)
        lease = _claim(host, first)
        assert lease["worker"] == "worker-1"
        # A rotated secret for the same worker must not take over its lease.
        _finish(host, second, lease, expected=409)
        # An unauthenticated/invalid bearer is rejected, and revocation takes
        # effect immediately for both endpoints.
        _claim(host, "not-a-secret", expected=403)
        assert revoke(root, handle) is True
        _, rotated = _worker(root, scope)
        _finish(host, rotated, lease, expected=409)
        _claim(host, first, expected=403)
        _finish(host, first, lease, expected=403)
        with pytest.raises(ValueError):
            finish(*scope, pin, lease["id"], lease["token"], "completed")
        if native:
            with pytest.raises(subprocess.CalledProcessError):
                invoke(
                    os.environ["OZMA_NATIVE_DELIVERY"],
                    root,
                    "finish",
                    pin,
                    lease["id"],
                    "completed",
                    lease["token"],
                )

        # Scope injection is malformed, not a way to widen a worker grant.
        call(
            host,
            "/maintenance/claim",
            method="POST",
            body={"workspace": "other"},
            expected=400,
            Authorization="Bearer " + rotated,
        )
        call(
            host,
            "/maintenance/claim?app=other",
            method="POST",
            body={},
            expected=403,
            Authorization="Bearer " + rotated,
        )
        call(
            host,
            "/maintenance/claim",
            method="POST",
            body={"pad": "x" * 1024},
            expected=413,
            Authorization="Bearer " + rotated,
        )
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "UPDATE worker_credentials SET expires=0 WHERE handle=?",
                (second_handle,),
            )
        _claim(host, second, 403)
        set_response(*scope, False)
        set_response(*scope, True)
        _claim(host, rotated, 403)


def test_worker_limits(tmp_path):
    root = tmp_path / "host"
    _, _, _, scope, _ = setup(root, tmp_path)
    for name, ttl in [
        ("invalid/id", 120),
        ("worker", True),
        ("worker", 0),
        ("worker", 86401),
    ]:
        with pytest.raises(ValueError):
            issue(*scope, name, ttl)
    for i in range(16):
        issue(*scope, f"worker-{i}", 120)
    with pytest.raises(ValueError):
        issue(*scope, "more", 120)
    set_response(*scope, False)
    with pytest.raises(PermissionError):
        issue(*scope, "more", 120)


@pytest.mark.parametrize("native", [False, True])
def test_worker_handoff_after_retry(tmp_path, native):
    root = tmp_path / "host"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    publish_cycle(root, binding, publisher, time.time_ns() // 1000000)
    _, one = _worker(root, scope, "one")
    _, two = _worker(root, scope, "two")
    with serve(root, native) as host:
        lease = _claim(host, one)
        assert _finish(host, one, lease, "retry")["state"] == "pending"
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute("UPDATE maintenance_jobs SET available=0")
        second = _claim(host, two)
        assert second["attempt"] == 2 and second["id"] == lease["id"]
        _finish(host, one, second, expected=409)
        assert _finish(host, two, second)["state"] == "completed"
