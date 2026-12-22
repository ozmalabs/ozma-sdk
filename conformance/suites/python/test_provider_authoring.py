import json
import os
from pathlib import Path
import stat
import subprocess

import pytest

from ozma_sdk.provider_desktop import FIELDS, issue_credential, write_plan


def binary():
    value = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not value:
        pytest.skip("native delivery required")
    return value


@pytest.mark.parametrize("operation", list(FIELDS))
def test_private_plan_authoring(operation, tmp_path):
    path = tmp_path / "plan.json"
    values = {
        key: "/tmp/" + key if key not in {"epoch", "capacity"} else "1"
        for key in FIELDS[operation]
    }
    assert write_plan(path, operation, values) == path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = json.loads(path.read_text())
    assert data == {
        "schema": "org.ozma.provider-admin/1",
        "operation": operation,
        **values,
    }
    with pytest.raises(FileExistsError):
        write_plan(path, operation, values)


def test_native_credential_private_output_and_no_overwrite(tmp_path):
    binary_path = Path(binary())
    assert binary_path.is_file()
    from test_native_provider import native_issue
    from test_remote_dispatch import prepare

    ledger = tmp_path / "provider.sqlite"
    _, pin = prepare(tmp_path)
    native_issue(ledger, pin)
    output = tmp_path / "credential.json"
    result = issue_credential(binary_path, ledger, pin, 120, 64, output)
    assert set(result) == {"handle", "status"}
    assert result["handle"] and result["status"] == "saved"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    credential = json.loads(output.read_text())
    assert credential.get("secret") and result["handle"] == credential["handle"]
    with pytest.raises(FileExistsError):
        issue_credential(binary_path, ledger, pin, 120, 64, output)


def test_native_issue_reader_private_output(tmp_path):
    binary_path = Path(binary())
    from test_native_provider import native_issue
    from test_remote_dispatch import prepare

    ledger = tmp_path / "provider.sqlite"
    _, pin = prepare(tmp_path)
    native_issue(ledger, pin)
    output = tmp_path / "reader.json"
    status = issue_credential(binary_path, ledger, pin, 120, 64, output, reader=True)
    assert status["status"] == "saved"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert json.loads(output.read_text()).get("secret")
