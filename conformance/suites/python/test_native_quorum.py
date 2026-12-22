"""Native provider quorum continuity against the Python ledger service."""

import json
import os
import subprocess
import threading

import pytest

from ozma_sdk.provider_quorum import Quorum
from ozma_sdk.provider_service import Server, issue
from test_provider_quorum import cluster
from test_remote_dispatch import operator_file


def _binary():
    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    return binary


def _config(path, endpoints, ledger, installation, owner, epoch, pin, capacity):
    cfg = {
        "endpoints": endpoints,
        "ledger": str(ledger),
        "installation": installation,
        "owner": owner,
        "epoch": epoch,
        "pin": pin,
        "capacity": capacity,
    }
    path.write_text(json.dumps(cfg))
    return cfg


def _activate(binary, config):
    return subprocess.run(
        [binary, "provider", "quorum", "activate", str(config)],
        capture_output=True,
        text=True,
    )


def _serve(binary, config):
    process = subprocess.Popen(
        [binary, "provider", "quorum", "serve", str(config), "--port", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    origin = json.loads(process.stdout.readline())["origin"]
    assert origin.startswith("http://127.0.0.1:")
    return process, origin


def _descriptor(pin, ident, job=1):
    return {
        "schema": "org.ozma.maintenance-operation/1",
        "id": ident,
        "operation": "record-service-request",
        "provider": "remote-ledger",
        "pin": pin,
        "evidence": "accepted",
        "job": job,
    }


def test_native_python_quorum_handoff_and_failures(tmp_path):
    binary = _binary()
    pin, installation = "a" * 64, "b" * 64
    capacity = 3
    with cluster(tmp_path) as (endpoints, members):
        ledger = tmp_path / "ledger.sqlite"
        _, secret = issue(ledger, pin, 120, capacity)

        native_cfg_path = tmp_path / "native-1.json"
        _config(
            native_cfg_path, endpoints, ledger, installation, "1" * 64, 1, pin, capacity
        )
        activated = _activate(binary, native_cfg_path)
        assert activated.returncode == 0, activated.stderr
        assert json.loads(activated.stdout)["epoch"] == 1

        native, native_origin = _serve(binary, native_cfg_path)
        py_owner = Quorum(endpoints, installation, "2" * 64, 2)
        try:
            # A Python client submits to the native owner.
            from ozma_sdk.remote_provider import RemoteLedger

            cfg = operator_file(tmp_path / "operator", native_origin, secret, pin)
            old = RemoteLedger(cfg, pin, capacity)
            old.capabilities()
            assert old.installation == installation
            desc = _descriptor(pin, "c" * 64)
            receipt = old.submit(desc)
            assert receipt["status"] == "accepted"

            py_owner.activate(pin, capacity)
            with pytest.raises(PermissionError):
                Quorum(endpoints, installation, "1" * 64, 1).remaining(pin, capacity)

            with pytest.raises(OSError):
                old.submit(_descriptor(pin, "9" * 64))
            second = tmp_path / "second"
            _, secret = issue(second, pin, 120, capacity)
            with Server(second, quorum=py_owner) as server:
                thread = threading.Thread(target=server.serve_forever, args=(0.02,))
                thread.start()
                try:
                    python_ledger = RemoteLedger(
                        operator_file(
                            tmp_path / "operator-py", server.origin, secret, pin
                        ),
                        pin,
                        capacity,
                    )
                    assert python_ledger.cancel(desc) == receipt
                    replay = _descriptor(pin, "c" * 64)
                    assert python_ledger.submit(replay) == receipt
                    with pytest.raises(OSError):
                        python_ledger.submit(_descriptor(pin, "c" * 64, job=99))

                    native2_path = tmp_path / "native-2.json"
                    _config(
                        native2_path,
                        endpoints,
                        ledger,
                        installation,
                        "3" * 64,
                        2,
                        pin,
                        capacity,
                    )
                    stale = _activate(binary, native2_path)
                    assert stale.returncode != 0

                    # Epoch 3 can take ownership; capacity and cancellation state
                    # remain in etcd across the language boundary.
                    cfg3_path = tmp_path / "native-3.json"
                    third = tmp_path / "third"
                    _, secret = issue(third, pin, 120, capacity)
                    _config(
                        cfg3_path,
                        endpoints,
                        third,
                        installation,
                        "3" * 64,
                        3,
                        pin,
                        capacity,
                    )
                    promoted = _activate(binary, cfg3_path)
                    assert promoted.returncode == 0, promoted.stderr
                    assert json.loads(promoted.stdout)["used"] == 1
                    process3, origin3 = _serve(binary, cfg3_path)
                    try:
                        native3 = RemoteLedger(
                            operator_file(
                                tmp_path / "operator-3", origin3, secret, pin
                            ),
                            pin,
                            capacity,
                        )
                        assert native3.cancel(desc) == receipt
                        assert (
                            native3.cancel(_descriptor(pin, "d" * 64))["status"]
                            == "cancelled"
                        )
                        assert (
                            native3.submit(_descriptor(pin, "d" * 64))["status"]
                            == "cancelled"
                        )
                        assert (
                            native3.submit(_descriptor(pin, "e" * 64))["status"]
                            == "accepted"
                        )
                        with pytest.raises(OverflowError):
                            native3.submit(_descriptor(pin, "f" * 64))
                        for member in members[1:]:
                            member.kill()
                            member.wait()
                        with pytest.raises(OSError):
                            native3.submit(desc)
                    finally:
                        process3.terminate()
                        process3.wait(timeout=5)
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            native.terminate()
            native.wait(timeout=5)

        # Loss of etcd majority must fail closed for activation and decisions.
        down = _activate(binary, tmp_path / "native-2.json")
        assert down.returncode != 0
        with pytest.raises((OSError, RuntimeError)):
            py_owner.decide(_descriptor(pin, "9" * 64), "submit", capacity)
