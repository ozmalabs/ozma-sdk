"""Native maintenance-dispatch CLI conformance with the Python API."""

import json
import os
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozma_sdk.maintenance_dispatch import control, grant, run, run_due
from ozma_sdk.maintenance_provider import LocalLedger
from test_maintenance_dispatch import prepare


@pytest.fixture
def native_delivery():
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        pytest.skip("OZMA_NATIVE_DELIVERY must name an executable")
    return binary


def invoke(binary, scope, ledger, *, due=False, extra=()):
    root, principal, workspace, binding = scope
    result = subprocess.run(
        [
            binary,
            "dispatch",
            "due" if due else "run",
            str(root),
            "--principal",
            principal,
            "--workspace",
            workspace,
            "--binding",
            binding,
            "--ledger",
            str(ledger),
            *extra,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
        env={"PATH": "/nonexistent"},
    )
    return json.loads(result.stdout) if result.returncode == 0 else result


def test_native_dispatch_permissions_and_receipt_compatibility(
    native_delivery, tmp_path
):
    scope, _, provider = prepare(tmp_path)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, provider.path)
    with pytest.raises(PermissionError):
        run(*scope, provider)

    grant(*scope, "execute", True)
    native = invoke(native_delivery, scope, provider.path)
    # The native invocation owns the first run; Python must observe its receipt.
    assert len(native) == 1 and native[0]["state"] == "completed"
    operation = native[0]["receipt"]["id"]
    assert native[0]["receipt"] == provider.lookup(operation)
    assert run(*scope, provider) == []


def test_native_dispatch_reconciles_lost_python_receipt(native_delivery, tmp_path):
    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    submit = provider.submit

    def lost(desc):
        submit(desc)
        raise OSError("lost reply")

    provider.submit = lost
    assert run(*scope, provider)[0]["state"] == "unknown"
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET available=0")
    reconciled = invoke(native_delivery, scope, provider.path)
    assert reconciled[0]["state"] == "completed"
    assert reconciled[0]["receipt"] == provider.lookup(reconciled[0]["receipt"]["id"])
    with sqlite3.connect(provider.path) as db:
        assert db.execute("SELECT count(*) FROM maintenance_requests").fetchone() == (
            1,
        )


def test_native_dispatch_suspension_capacity_and_provider_errors(
    native_delivery, tmp_path
):
    scope, pin, provider = prepare(tmp_path, cycles=3, maxPerRun=2, receiptCapacity=2)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, provider.path)
    grant(*scope, "execute", True)
    grant(*scope, "control", True)
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        control(
            db,
            "alice",
            dict(
                principal="alice",
                workspace=scope[2],
                binding=scope[3],
                id=3,
                pin=pin,
                revision=0,
                action="suspend",
            ),
        )
    assert [j["id"] for j in invoke(native_delivery, scope, provider.path)] == [7, 11]

    other = LocalLedger(tmp_path / "wrong-ledger", 1)
    with pytest.raises(ValueError):
        run(*scope, other)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, other.path)
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        control(
            db,
            "alice",
            dict(
                principal="alice",
                workspace=scope[2],
                binding=scope[3],
                id=3,
                pin=pin,
                revision=1,
                action="resume",
            ),
        )
    assert invoke(native_delivery, scope, provider.path)[0]["state"] == "failed"


def test_native_python_mixed_dispatch_contention(native_delivery, tmp_path):
    scope, _, provider = prepare(tmp_path, cycles=4)
    grant(*scope, "execute", True)

    def work(index):
        return (
            invoke(native_delivery, scope, provider.path)
            if index % 2 == 0
            else run(*scope, provider)
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(work, range(8)))
    completed = [item for batch in results for item in batch]
    assert len(completed) == 4
    assert len({item["receipt"]["id"] for item in completed}) == 4
    assert all(item["state"] == "completed" for item in completed)


@pytest.mark.parametrize("native_first", [False, True])
def test_shared_schedule(native_delivery, tmp_path, native_first):
    scope, _, provider = prepare(tmp_path, cycles=2, maxPerRun=1)
    grant(*scope, "execute", True)

    def native():
        return invoke(native_delivery, scope, provider.path, due=True)

    def python():
        return run_due(*scope, provider)

    first, second = (native, python) if native_first else (python, native)
    assert first()[0]["id"] == 3
    assert second() == []
    with sqlite3.connect(scope[0] / "dispatch-schedule.sqlite") as db:
        assert db.execute("select count(*) from schedule").fetchone() == (1,)
        db.execute("update schedule set next_due_ns=0")
    assert second()[0]["id"] == 7


def test_wrong_provider_and_limits(native_delivery, tmp_path):
    scope, _, provider = prepare(tmp_path, provider="ozagia-console")
    grant(*scope, "execute", True)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, provider.path)
    for args in [
        ("--memory-mib", "1"),
        ("--cpu-seconds", "0"),
        ("--file-mib", "0"),
        ("--binding", "other"),
    ]:
        with pytest.raises(subprocess.CalledProcessError) as exc:
            invoke(native_delivery, scope, provider.path, extra=args)
        assert b"limit" in exc.value.stderr or b"repeated" in exc.value.stderr


@pytest.mark.parametrize("native_recovery", [False, True])
@pytest.mark.parametrize("damage", [None, "descriptor", "receipt"])
def test_native_interrupted_commit(native_delivery, tmp_path, native_recovery, damage):
    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    owner = scope[0] / "host.sqlite"
    with sqlite3.connect(owner) as db:
        db.execute(
            "CREATE TRIGGER interrupt BEFORE UPDATE OF receipt ON dispatch_records BEGIN SELECT RAISE(ABORT,'lost owner commit'); END"
        )
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, provider.path)
    with sqlite3.connect(owner) as db:
        assert db.execute("SELECT state,attempt FROM maintenance_jobs").fetchone() == (
            "running",
            1,
        )
        db.execute("DROP TRIGGER interrupt")
        db.execute("UPDATE maintenance_jobs SET deadline=0")
    with sqlite3.connect(provider.path) as db:
        original = json.loads(
            db.execute("SELECT receipt FROM maintenance_requests").fetchone()[0]
        )
        if damage == "descriptor":
            db.execute(
                "UPDATE maintenance_requests SET descriptor=json_set(descriptor,'$.job',99)"
            )
        if damage == "receipt":
            db.execute(
                "UPDATE maintenance_requests SET receipt=json_set(receipt,'$.reference','incorrect')"
            )
    result = (
        invoke(native_delivery, scope, provider.path)
        if native_recovery
        else run(*scope, provider)
    )
    assert result[0]["state"] == ("unknown" if damage else "completed")
    assert result[0]["receipt"] == (None if damage else original)
    with sqlite3.connect(owner) as db:
        assert db.execute("SELECT attempt FROM maintenance_jobs").fetchone() == (1,)
    with sqlite3.connect(provider.path) as db:
        assert db.execute("SELECT count(*) FROM maintenance_requests").fetchone() == (
            1,
        )


def test_private_native_ledger(native_delivery, tmp_path):
    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    link = tmp_path / "link"
    link.symlink_to(provider.path)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, link)
    provider.path.chmod(0o644)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, scope, provider.path)
    fresh = tmp_path / "new-ledger"
    receipt = invoke(native_delivery, scope, fresh)[0]["receipt"]
    assert fresh.stat().st_mode & 0o777 == 0o600
    assert LocalLedger(fresh, 64).lookup(receipt["id"]) == receipt
