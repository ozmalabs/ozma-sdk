import json
import sqlite3
import subprocess

import pytest

from ozma_sdk.provider_pack import apply_increment, export_increment
from test_native_provider import NativeServer, native_binary, native_issue
from test_provider_transfer import owner, operator_file, native_run
from ozma_sdk.remote_provider import RemoteLedger


def native(*args):
    return subprocess.run(
        [native_binary(), "provider", *map(str, args)],
        check=True,
        capture_output=True,
        text=True,
    )


def test_witness_loss_and_fencing(tmp_path):
    scope, pin = owner(tmp_path)
    src = tmp_path / "live"
    dst = tmp_path / "recovered"
    authority = tmp_path / "authority"
    _, secret = native_issue(src, pin)
    installation = json.loads(native("status", src).stdout)["installation"]
    plan = tmp_path / "plan"
    plan.touch(mode=0o600)
    intent = dict(
        schema="org.ozma.provider-admin/1",
        operation="guard",
        ledger=str(src),
        authority=str(authority),
        installation=installation,
        epoch="0",
    )
    plan.write_text(json.dumps(intent))
    approval = json.loads(native("plan", plan).stdout)["approval"]
    assert not authority.exists()
    plan.write_text(json.dumps(dict(intent, epoch="1")))
    with pytest.raises(subprocess.CalledProcessError):
        native("plan", plan, "--approve", approval)
    plan.write_text(json.dumps(intent))
    assert json.loads(native("plan", plan, "--approve", approval).stdout)["epoch"] == 1
    with NativeServer(src) as host:
        config = operator_file(tmp_path / "config", host.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)
        first = native_run(scope, config)[0]["receipt"]
        desc = dict(
            schema="org.ozma.maintenance-operation/1",
            provider="remote-ledger",
            operation="record-service-request",
            evidence="accepted",
            id="d" * 64,
            pin=pin,
            job=17,
        )
        canceled = client.cancel(desc)
        offline = tmp_path / "offline"
        authority.rename(offline)
        with pytest.raises(OSError):
            client.capabilities()
        offline.rename(authority)
        result = json.loads(native("recover", dst, authority, installation, 1).stdout)
        assert result["epoch"] == 2 and result["decisions"] == 2
        assert not json.loads(native("status", src).stdout)["ownership"]["current"]
        assert json.loads(native("status", dst).stdout)["ownership"]["current"]
        with pytest.raises(OSError):
            client.capabilities()
        with pytest.raises(subprocess.CalledProcessError):
            native_issue(src, pin)
        with pytest.raises(subprocess.CalledProcessError):
            native("recover", tmp_path / "stale", authority, installation, 1)
    _, fresh = native_issue(dst, pin)
    with NativeServer(dst) as host:
        config = operator_file(tmp_path / "config", host.origin, fresh, pin)
        assert native_run(scope, config) == []
        client = RemoteLedger(config, pin, 64)
        assert client.submit(desc) == canceled
        assert client.submit(dict(desc, id=first["id"], job=3)) == first
        client.submit(dict(desc, id="e" * 64, job=18))
    dst.unlink()
    assert (
        json.loads(
            native("recover", tmp_path / "new", authority, installation, 2).stdout
        )["decisions"]
        == 3
    )


def test_native_prepare_move_retry_and_pack_continuity(tmp_path):
    scope, pin = owner(tmp_path)
    source, target = tmp_path / "source.sqlite", tmp_path / "target.sqlite"
    replica, baseline, destination = (
        tmp_path / "replica.sqlite",
        tmp_path / "baseline.sqlite",
        tmp_path / "destination.sqlite",
    )
    _, secret = native_issue(source, pin)
    with NativeServer(source) as server:
        config = operator_file(tmp_path / "client.json", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)  # noqa: F405
        client.capabilities()
        installation = client.installation
        first = native_run(scope, config)[0]["receipt"]
        assert json.loads(native("replicate", source, baseline).stdout)["added"] == 1
        desc = dict(
            schema="org.ozma.maintenance-operation/1",
            provider="remote-ledger",
            operation="record-service-request",
            evidence="accepted",
            id="d" * 64,
            pin=pin,
            job=17,
        )
        client.cancel(desc)
        prepared = json.loads(native("prepare", target).stdout)
        nonce = prepared["target"]

        with pytest.raises(subprocess.CalledProcessError):
            native_issue(target, pin)
        with pytest.raises(subprocess.CalledProcessError):
            native("move", source, target, tmp_path, installation, nonce)
        with pytest.raises((PermissionError, ValueError, OSError)):
            client.capabilities()

        event = json.loads(
            native("move", source, target, replica, installation, nonce).stdout
        )
        assert event == json.loads(
            native("move", source, target, replica, installation, nonce).stdout
        )
        assert event["count"] == 2
        from ozma_sdk.provider_telemetry import metrics

        assert metrics(source)["retired"] == 1
        with pytest.raises(sqlite3.IntegrityError):
            from ozma_sdk.provider_service import issue

            issue(source, pin, 120, 64)

    _, new_secret = native_issue(target, pin)
    with NativeServer(target) as server:
        operator_file(config, server.origin, new_secret, pin)
        assert native_run(scope, config) == []

    # Exercise the native pack CLI in both directions against real provider decisions.
    first_pack = tmp_path / "first.ozro"
    delta_pack = tmp_path / "delta.ozro"
    first_pin = json.loads(native("export", baseline, first_pack).stdout)["pin"]
    delta_pin = json.loads(
        native("export", replica, delta_pack, "--base", baseline).stdout
    )["pin"]
    with pytest.raises(subprocess.CalledProcessError):
        native("apply", delta_pack, delta_pin, destination)
    native("apply", first_pack, first_pin, destination)
    native("apply", delta_pack, delta_pin, destination)
    native("apply", delta_pack, delta_pin, destination)
    with sqlite3.connect(destination) as db:
        ids = {
            json.loads(row[0])["id"]
            for row in db.execute("select receipt from replica_requests")
        }
    assert ids == {first["id"], desc["id"]}

    # Python exporter/applicator must interoperate with native-produced images.
    py_base, py_delta, py_dest = (
        tmp_path / "py-base.ozro",
        tmp_path / "py-delta.ozro",
        tmp_path / "py-dest.sqlite",
    )
    base_pin = export_increment(baseline, py_base)
    increment_pin = export_increment(replica, py_delta, base=baseline)
    native("apply", py_base, base_pin, tmp_path / "other")
    native("apply", py_delta, increment_pin, tmp_path / "other")
    apply_increment(first_pack, first_pin, py_dest)
    with pytest.raises(ValueError):
        apply_increment(py_delta, "0" * len(delta_pin), py_dest)
    apply_increment(delta_pack, delta_pin, py_dest)
    apply_increment(py_delta, increment_pin, py_dest)


def test_scoped_reader(tmp_path):
    _, pin = owner(tmp_path)
    source = tmp_path / "provider"
    dst = tmp_path / "archive"
    _, secret = native_issue(source, pin)
    reader = json.loads(
        native("issue-reader", source, pin, "--ttl", "120", "--capacity", "64").stdout
    )
    with NativeServer(source) as server:
        write = operator_file(tmp_path / "writer", server.origin, secret, pin)
        read = operator_file(tmp_path / "reader", server.origin, reader["secret"], pin)
        client = RemoteLedger(write, pin, 64)
        client.capabilities()
        for i in range(7):
            desc = dict(
                schema="org.ozma.maintenance-operation/1",
                provider="remote-ledger",
                operation="record-service-request",
                evidence="accepted",
                id=f"{i:064x}",
                pin=pin,
                job=i + 1,
            )
            client.submit(desc)
        with pytest.raises(PermissionError):
            RemoteLedger(read, pin, 64).cancel(desc)

        def sync(config):
            return json.loads(
                native("sync", config, pin, 64, client.installation, dst).stdout
            )

        with pytest.raises(subprocess.CalledProcessError):
            sync(write)
        assert [sync(read)["added"] for _ in range(3)] == [4, 3, 0]
        native("revoke", source, reader["handle"])
        with pytest.raises(subprocess.CalledProcessError):
            sync(read)
