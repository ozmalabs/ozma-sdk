"""Conformance tests for sequence-fenced worker claim recovery."""

import secrets
import sqlite3
import time

import pytest

from test_document_composition import call, serve
from test_maintenance_queue import publish_cycle, setup
from test_worker_access import _finish, _worker
from ozma_sdk.worker_access import revoke


@pytest.mark.parametrize("native", [False, True])
def test_empty_replay_and_expiry(tmp_path, native):
    root = tmp_path / "host"
    _, binding, _, scope, publisher = setup(root, tmp_path)
    handle, credential = _worker(root, scope)
    empty, live = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with serve(root, native) as host:
        _claim(host, credential, 2, live, 409)
        _claim(host, credential, 1, empty, 204)
    publish_cycle(root, binding, publisher, time.time_ns() // 1_000_000)
    with serve(root, not native) as host:
        _claim(host, credential, 1, empty, 204)
        lease = _claim(host, credential, 2, live)
        assert lease["attempt"] == 1
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute("SELECT count(*) FROM worker_recovery").fetchone() == (1,)
            assert live not in str(
                db.execute("SELECT * FROM worker_recovery").fetchall()
            )
            db.execute("UPDATE maintenance_jobs SET deadline=0")
        _claim(host, credential, 2, live, 409)
        assert revoke(root, handle)
        _claim(host, credential, 2, live, 403)
        with sqlite3.connect(root / "host.sqlite") as db:
            assert db.execute("SELECT count(*) FROM worker_recovery").fetchone() == (0,)


def _claim(host, credential, sequence, token, expected=200):
    return call(
        host,
        "/maintenance/claim",
        method="POST",
        body={"sequence": sequence, "token": token},
        expected=expected,
        Authorization="Bearer " + credential,
    )


@pytest.mark.parametrize("native", [False, True])
def test_claim_sequence_validation_and_replay(tmp_path, native):
    root = tmp_path / "host"
    _, binding, _, scope, publisher = setup(root, tmp_path)
    publish_cycle(root, binding, publisher, time.time_ns() // 1_000_000)
    _, credential = _worker(root, scope)

    with serve(root, native) as host:
        token1 = secrets.token_urlsafe(32)
        lease1 = _claim(host, credential, 1, token1)
        assert lease1["token"] == token1
        assert "sequence" not in lease1
        assert _claim(host, credential, 1, token1) == lease1
        _claim(host, credential, 1, secrets.token_urlsafe(32), 409)
        _claim(host, credential, 0, secrets.token_urlsafe(32), 400)
        token2 = secrets.token_urlsafe(32)
        _claim(host, credential, 2, token2, 409)  # current lease is running

        for body in (
            {"sequence": 1},
            {"sequence": True, "token": secrets.token_urlsafe(32)},
            {"sequence": 1.5, "token": secrets.token_urlsafe(32)},
            {"sequence": 1, "token": ""},
            {"sequence": 1, "token": secrets.token_urlsafe(32), "extra": 1},
        ):
            call(
                host,
                "/maintenance/claim",
                method="POST",
                body=body,
                expected=400,
                Authorization="Bearer " + credential,
            )

    with serve(root, not native) as restarted:
        assert _claim(restarted, credential, 1, token1) == lease1
        receipt = _finish(restarted, credential, lease1, "completed")
        _claim(restarted, credential, 1, token1, 409)
        _claim(restarted, credential, 2, token1, 409)
        assert _claim(restarted, credential, 2, token2, 204) == b""
        _claim(restarted, credential, 1, token1, 409)
        assert _finish(restarted, credential, lease1) == receipt


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("outcome", ["completed", "failed", "retry"])
def test_finish_receipt_survives_owner_restart_and_retry_handoff(
    tmp_path, native, outcome
):
    root = tmp_path / "host"
    _, binding, _, scope, publisher = setup(root, tmp_path)
    publish_cycle(root, binding, publisher, time.time_ns() // 1_000_000)
    _, first = _worker(root, scope, "first")
    _, second = _worker(root, scope, "second")
    token1 = secrets.token_urlsafe(32)
    token2 = secrets.token_urlsafe(32)

    with serve(root, native) as host:
        lease = _claim(host, first, 1, token1)
        receipt = _finish(host, first, lease, outcome)
        assert _finish(host, first, lease, outcome) == receipt
        _finish(
            host, first, lease, "completed" if outcome != "completed" else "failed", 409
        )

    if outcome == "retry":
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute("UPDATE maintenance_jobs SET available=0")
        with serve(root, not native) as host:
            next_lease = _claim(host, second, 1, token2)
            assert next_lease["attempt"] == lease["attempt"] + 1
            assert next_lease["id"] == lease["id"]
            assert _finish(host, first, lease, "retry") == receipt
            _finish(host, first, lease, "completed", 409)
            second_receipt = _finish(host, second, next_lease, "completed")
            assert second_receipt["state"] == "completed"
            assert _finish(host, first, lease, "retry") == receipt

    with serve(root, not native) as host:
        assert _finish(host, first, lease, outcome) == receipt
