import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


TOOL = Path(__file__).resolve().parents[3] / "tools" / "qualify_provider_device.py"


def native():
    value = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not value or not Path(value).is_file() or not os.access(value, os.X_OK):
        pytest.skip("OZMA_NATIVE_DELIVERY must name an executable native delivery")
    return value


def invoke(binary, directory, phase, *extra, check=True):
    return subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--binary",
            binary,
            "--directory",
            str(directory),
            "--passes",
            "1",
            "--phase",
            phase,
            *extra,
        ],
        check=check,
        text=True,
        capture_output=True,
    )


def test_device_run_isolated_and_recovers_native_provider(tmp_path):
    binary = native()
    result = json.loads(invoke(binary, tmp_path, "run").stdout)
    assert result["status"] == "passed"
    assert result["qualification"]["recovered"] == 64
    assert (
        tmp_path
        / "ozma-provider-device-qualification"
        / ".ozma-provider-device-qualification"
    ).is_file()


def test_device_prepare_verify_same_boot_and_lost_evidence(tmp_path):
    binary = native()
    invoke(binary, tmp_path, "prepare")
    verified = json.loads(invoke(binary, tmp_path, "verify").stdout)
    assert verified["phase"] in ("same-boot", "verified")
    state = tmp_path / "ozma-provider-device-qualification" / "reboot-state.json"
    data = json.loads(state.read_text())
    data["evidence"] = {}
    state.write_text(json.dumps(data))
    assert invoke(binary, tmp_path, "verify", check=False).returncode != 0


def test_device_isolation_and_endurance(tmp_path):
    binary = native()
    invoke(binary, tmp_path, "run")
    refused = invoke(binary, tmp_path, "run", check=False)
    assert refused.returncode != 0
    other = tmp_path / "endurance"
    other.mkdir()
    report = json.loads(invoke(binary, other, "endurance", "--cycles", "2").stdout)
    assert report["cycleCount"] == 2
    assert report["observedWrites"] > 0
    assert report["peakRssKiB"] > 0
    assert report["recovered"] == 128
    assert report["architecture"] and report["boot"] and report["filesystem"]


def test_require_arm_rejects_before_creating_data(tmp_path):
    binary = native()
    result = invoke(binary, tmp_path, "run", "--require-arm", check=False)
    if os.uname().machine.lower() in ("arm", "armv6l", "armv7l", "aarch64", "arm64"):
        assert result.returncode == 0
    else:
        assert result.returncode != 0
        assert not (tmp_path / "ozma-provider-device-qualification").exists()
