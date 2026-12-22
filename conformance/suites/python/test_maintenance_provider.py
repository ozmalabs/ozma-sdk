import os

import pytest

from ozma_sdk.maintenance_provider import LocalLedger


def descriptor(operation_id="a" * 64, *, pin="b" * 64, job=1):
    return {
        "schema": "org.ozma.maintenance-operation/1",
        "operation": "record-service-request",
        "id": operation_id,
        "pin": pin,
        "job": job,
        "provider": "local-ledger",
        "evidence": "accepted",
    }


def test_receipt_replay_and_persistence(tmp_path):
    path = tmp_path / "ledger.sqlite"
    ledger = LocalLedger(path, 2)
    assert ledger.capabilities() == {
        "schema": "org.ozma.maintenance-provider/1",
        "provider": "local-ledger",
        "operation": "record-service-request",
        "evidence": "accepted",
    }
    receipt = ledger.submit(descriptor())
    assert set(receipt) == {
        "schema",
        "id",
        "provider",
        "status",
        "reference",
        "acceptedAtMs",
    }
    assert receipt["schema"] == "org.ozma.maintenance-receipt/1"
    assert receipt["id"] == "a" * 64 and receipt["provider"] == "local-ledger"
    assert receipt["status"] == "accepted" and len(receipt["reference"]) == 64
    assert type(receipt["acceptedAtMs"]) is int
    assert ledger.submit(descriptor()) == receipt
    assert LocalLedger(path, 2).lookup("a" * 64) == receipt
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_conflicts_capacity_and_capacity_reopen(tmp_path):
    path = tmp_path / "ledger.sqlite"
    ledger = LocalLedger(path, 1)
    ledger.submit(descriptor())
    with pytest.raises(ValueError):
        ledger.submit(descriptor(pin="c" * 64))
    with pytest.raises(OverflowError):
        ledger.submit(descriptor("d" * 64))
    with pytest.raises(ValueError):
        LocalLedger(path, 2)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {**descriptor(), "extra": "no"},
        {**descriptor(), "id": "A" * 64},
        {**descriptor(), "pin": "x" * 64},
        {**descriptor(), "job": True},
        {**descriptor(), "job": 0},
    ],
)
def test_rejects_unsupported_descriptors(tmp_path, bad):
    with pytest.raises(ValueError):
        LocalLedger(tmp_path / "ledger.sqlite", 3).submit(bad)


@pytest.mark.parametrize("capacity", [0, 1025, True, 1.5])
def test_capacity_validation(tmp_path, capacity):
    with pytest.raises(ValueError):
        LocalLedger(tmp_path / "ledger.sqlite", capacity)
