import json
import os
import subprocess
import sqlite3

import pytest

from ozma_sdk.maintenance_dispatch import run
from ozma_sdk.remote_provider import RemoteLedger
from test_remote_dispatch import (
    native_run,
    operator_file,
    prepare,
    revoke,
    Server,
)


def native_binary():
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary:
        pytest.skip("native delivery required")
    return binary


def test_replica_and_restart(tmp_path):
    from ozma_sdk.provider_replica import replicate

    scope, pin = prepare(tmp_path)
    src = tmp_path / "remote.sqlite"
    dst = tmp_path / "copy"
    _, secret = native_issue(src, pin)
    with NativeServer(src) as host:
        config = operator_file(tmp_path / "client", host.origin, secret, pin)
        receipt = native_run(scope, config)[0]["receipt"]
        assert replicate(src, dst)["added"] == 1
        remote = RemoteLedger(config, pin, 64)
        desc = dict(
            schema="org.ozma.maintenance-operation/1",
            id="c" * 64,
            pin=pin,
            provider="remote-ledger",
            operation="record-service-request",
            job=5,
            evidence="accepted",
        )
        assert remote.cancel(desc) == remote.submit(desc)
        host.process.kill()
        host.process.wait()
    with NativeServer(src) as host:
        operator_file(config, host.origin, secret, pin)
        assert native_run(scope, config) == []
        assert RemoteLedger(config, pin, 64).submit(desc)["status"] == "cancelled"
    assert replicate(src, dst)["added"] == 1 and replicate(src, dst)["added"] == 0
    stats = json.loads(
        subprocess.check_output([native_binary(), "provider", "status", src])
    )
    assert (
        stats["remaining"] == 62
        and stats["used"] == 2
        and stats["cancelled"] == 1
        and stats["databaseBytes"] > 0
        and stats["activeCredentials"] == 1
    )
    assert secret.encode() not in dst.read_bytes()
    with sqlite3.connect(src) as db:
        db.execute("DELETE FROM maintenance_requests WHERE id=?", (receipt["id"],))
    with pytest.raises(ValueError):
        replicate(src, dst)
    with sqlite3.connect(dst) as db:
        assert db.execute("SELECT count(*) FROM replica_requests").fetchone() == (2,)


def native_issue(path, pin):
    result = subprocess.run(
        [
            native_binary(),
            "provider",
            "issue",
            str(path),
            pin,
            "--ttl",
            "120",
            "--capacity",
            "64",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    value = json.loads(result.stdout)
    assert set(value) >= {"handle", "secret"}
    return value["handle"], value["secret"]


def native_revoke(path, handle):
    subprocess.run(
        [native_binary(), "provider", "revoke", str(path), handle],
        check=True,
        capture_output=True,
        text=True,
    )


class NativeServer:
    def __init__(self, path):
        self.path = path
        self.process = None
        self.origin = None

    def __enter__(self):
        self.process = subprocess.Popen(
            [native_binary(), "provider", "serve", str(self.path), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        line = self.process.stdout.readline()
        if not line:
            stderr = self.process.stderr.read()
            raise AssertionError(
                f"native provider server exited without origin: {stderr}"
            )
        self.origin = json.loads(line)["origin"]
        return self

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def test_native_provider_issue_serve_rotation_and_revocation(tmp_path):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider.sqlite"
    handle, secret = native_issue(path, pin)
    with NativeServer(path) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)
        capabilities = client._post("capabilities", {})
        assert isinstance(capabilities["installation"], str)
        assert len(capabilities["installation"]) == 64
        assert all(c in "0123456789abcdef" for c in capabilities["installation"])
        assert native_run(scope, config)[0]["state"] == "completed"
        native_revoke(path, handle)
        with pytest.raises((PermissionError, ValueError, OSError)):
            client.capabilities()
        replacement, rotated = native_issue(path, pin)
        operator_file(config, server.origin, rotated, pin)
        assert native_run(scope, config) == []
        native_revoke(path, replacement)
        with pytest.raises((PermissionError, ValueError, OSError)):
            RemoteLedger(config, pin, 64).capabilities()


@pytest.mark.parametrize("native_first", [True, False])
def test_native_and_python_provider_share_sqlite_ledger(tmp_path, native_first):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "shared.sqlite"
    handle, secret = native_issue(path, pin)
    with NativeServer(path) as native:
        native_config = operator_file(
            tmp_path / "native.json", native.origin, secret, pin
        )
        if native_first:
            assert native_run(scope, native_config)[0]["state"] == "completed"
        with Server(path) as python:
            py_handle, py_secret = __import__(
                "ozma_sdk.provider_service", fromlist=["issue"]
            ).issue(path, pin, 120, 64)
            py_config = operator_file(
                tmp_path / "python.json", python.origin, py_secret, pin
            )
            if native_first:
                assert run(*scope, RemoteLedger(py_config, pin, 64)) == []
            else:
                assert (
                    run(*scope, RemoteLedger(py_config, pin, 64))[0]["state"]
                    == "completed"
                )
                assert native_run(scope, native_config) == []
            revoke(path, py_handle)
    native_revoke(path, handle)


def test_native_provider_dedup_and_different_ledger_rejected(tmp_path):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider.sqlite"
    handle, secret = native_issue(path, pin)
    with NativeServer(path) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        assert native_run(scope, config)[0]["state"] == "completed"
        assert native_run(scope, config) == []
        other = tmp_path / "other.sqlite"
        other_handle, other_secret = native_issue(other, pin)
        with NativeServer(other) as other_server:
            other_config = operator_file(
                tmp_path / "other.json", other_server.origin, other_secret, pin
            )
            with pytest.raises(
                (PermissionError, ValueError, OSError, subprocess.CalledProcessError)
            ):
                native_run(scope, other_config)
        native_revoke(other, other_handle)
    native_revoke(path, handle)


def test_native_provider_recovers_interrupted_cancellation(tmp_path):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider.sqlite"
    handle, secret = native_issue(path, pin)
    with NativeServer(path) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)

        def lose_cancel(desc):
            client.cancel(desc)
            raise OSError("lost cancellation reply")

        client.submit = lose_cancel
        assert run(*scope, client)[0]["state"] == "unknown"
        with __import__("sqlite3").connect(scope[0] / "host.sqlite") as db:
            db.execute("UPDATE maintenance_jobs SET available=0")
        result = native_run(scope, config)
        assert result[0]["state"] == "cancelled"
        assert result[0]["receipt"]["status"] == "cancelled"
    native_revoke(path, handle)
