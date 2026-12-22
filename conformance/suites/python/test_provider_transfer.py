import json, sqlite3, subprocess
import pytest
from ozma_sdk.provider_transfer import prepare, transfer
from ozma_sdk.provider_service import issue
from ozma_sdk.provider_pack import export_increment, apply_increment
from ozma_sdk.remote_provider import RemoteLedger
from test_native_provider import native_issue, native_binary, NativeServer
from test_remote_dispatch import prepare as owner, operator_file, native_run


def test_fenced_move_and_delta(tmp_path):
    scope, pin = owner(tmp_path)
    source, target, replica, baseline, dest = [
        tmp_path / k for k in ("source", "target", "replica", "baseline", "dest")
    ]
    _, secret = native_issue(source, pin)
    with NativeServer(source) as server:
        config = operator_file(tmp_path / "client", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)
        client.capabilities()
        installation = client.installation
        receipt = native_run(scope, config)[0]["receipt"]

        def sync(path):
            return json.loads(
                subprocess.check_output(
                    [native_binary(), "provider", "replicate", source, path]
                )
            )

        assert sync(baseline)["added"] == 1 and sync(baseline)["added"] == 0
        desc = dict(
            schema="org.ozma.maintenance-operation/1",
            provider="remote-ledger",
            operation="record-service-request",
            evidence="accepted",
            id="c" * 64,
            pin=pin,
            job=9,
        )
        canceled = client.cancel(desc)
        nonce = prepare(target)
        with pytest.raises(subprocess.CalledProcessError):
            native_issue(target, pin)
        with pytest.raises(ValueError):
            transfer(source, target, replica, installation, "wrong")
        client.capabilities()
        # Simulate an unavailable replica destination after durable retirement.
        with pytest.raises(OSError):
            transfer(source, target, tmp_path, installation, nonce)
        with pytest.raises(PermissionError):
            client.capabilities()
        from ozma_sdk.provider_telemetry import metrics

        assert (
            metrics(source)["retired"] == 1
            and metrics(source)["active-credentials"] == 0
        )
        with pytest.raises(sqlite3.IntegrityError):
            issue(source, pin, 120, 64)
        with pytest.raises(subprocess.CalledProcessError):
            native_issue(source, pin)
        other = tmp_path / "other"
        wrong = prepare(other)
        with pytest.raises(ValueError):
            transfer(source, other, replica, installation, wrong)
        event = transfer(source, target, replica, installation, nonce)
        assert (
            event == transfer(source, target, replica, installation, nonce)
            and event["count"] == 2
        )
    _, new = native_issue(target, pin)
    assert metrics(target)["retired"] == 0 and metrics(target)["cancellations"] == 1
    with NativeServer(target) as server:
        operator_file(config, server.origin, new, pin)
        assert native_run(scope, config) == []
        assert RemoteLedger(config, pin, 64).submit(desc) == canceled
    first, delta = tmp_path / "first.ozro", tmp_path / "delta.ozro"
    a = export_increment(baseline, first)
    b = export_increment(replica, delta, base=baseline)
    from ozma_sdk.ozmapack_ro import Image

    with Image(delta, pin=b) as pack:
        entry = pack.resolve("provider-evidence")
        payload = json.loads(entry.read(0, entry.size))
        assert [edit["path"] for edit in payload["edits"]] == [[desc["id"]]]
        assert secret not in json.dumps(payload)
    with pytest.raises(ValueError):
        apply_increment(delta, b, dest)
    apply_increment(first, a, dest)
    apply_increment(delta, b, dest)
    apply_increment(delta, b, dest)
    with sqlite3.connect(dest) as db:
        assert {
            json.loads(r[0])["id"]
            for r in db.execute("select receipt from replica_requests")
        } == {receipt["id"], desc["id"]}
