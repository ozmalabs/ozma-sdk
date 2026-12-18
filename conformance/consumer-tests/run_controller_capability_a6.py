#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run SDK-owned A6 consumer checks against read-only controller and OS trees."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess

SDK = Path(__file__).resolve().parents[2]
TEST = Path(__file__).with_name("controller_capability_a6.rs").resolve()
VECTOR = SDK / "conformance/golden/controller-capability-ml-dsa-65-a6-v1.json"
LOCK = Path("/applications/data/projects/ozmadev/.worker-recovery/heavy.lock")
CONSUMER_PATHS = (
    "ozma-capability/Cargo.toml",
    "ozma-capability/src/signing.rs",
    "core/ozmad/Cargo.toml",
    "core/ozmad/tests/controller_capability_a6_vector.rs",
    "docs/test-vectors/controller-capability-ml-dsa-65-a6-v1.json",
)


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def source_snapshot(root: Path) -> tuple[str, str]:
    paths = tuple(path for path in CONSUMER_PATHS if (root / path).exists())
    dirty = git(root, "status", "--porcelain=v1", "--", *paths)
    return git(root, "rev-parse", "HEAD"), dirty


def assert_snapshot(root: Path, expected: tuple[str, str]) -> None:
    actual = source_snapshot(root)
    if actual != expected:
        raise RuntimeError(
            f"consumer checkout changed during test: {root}; "
            f"before={expected!r}; after={actual!r}"
        )


def check_host_admission() -> None:
    pressure = Path("/proc/pressure/memory").read_text(encoding="ascii")
    full = next((line for line in pressure.splitlines() if line.startswith("full ")), "")
    avg10 = float(
        next(
            (part.split("=", 1)[1] for part in full.split() if part.startswith("avg10=")),
            "0",
        )
    )
    stat = Path("/proc/meminfo").read_text(encoding="ascii")
    available_kb = int(
        next(line.split()[1] for line in stat.splitlines() if line.startswith("MemAvailable:"))
    )
    if avg10 >= 1.0 or available_kb < 2 * 1024 * 1024:
        raise RuntimeError(
            f"memory pressure admission denied: PSI full avg10={avg10}; "
            f"MemAvailable={available_kb} KiB"
        )


def run_locked(command: list[str], env: dict[str, str]) -> int:
    check_host_admission()
    print("command=flock " + str(LOCK) + " " + " ".join(command), flush=True)
    return subprocess.run(
        ["flock", "-w", "3600", str(LOCK), *command], env=env, check=False
    ).returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller-root", required=True, type=Path)
    parser.add_argument("--os-root", required=True, type=Path)
    parser.add_argument("--build-root", required=True, type=Path)
    args = parser.parse_args()
    controller = args.controller_root.resolve()
    os_root = args.os_root.resolve()
    capability_manifest = controller / "ozma-capability/Cargo.toml"
    controller_source = controller / "ozma-capability/src/signing.rs"
    os_vector = os_root / "docs/test-vectors/controller-capability-ml-dsa-65-a6-v1.json"
    os_test = os_root / "core/ozmad/tests/controller_capability_a6_vector.rs"
    if not capability_manifest.is_file() or not controller_source.is_file():
        parser.error(f"not a controller workspace: {controller}")
    if not os_vector.is_file() or not os_test.is_file():
        parser.error(f"OzmaOS consumer vector/test is missing: {os_root}")

    vector_bytes = VECTOR.read_bytes()
    if os_vector.read_bytes() != vector_bytes:
        parser.error("SDK and OzmaOS A6 fixture bytes differ")
    controller_snapshot = source_snapshot(controller)
    os_snapshot = source_snapshot(os_root)
    print(f"controller_revision={controller_snapshot[0]}")
    print(f"controller_signing_blob={git(controller, 'rev-parse', 'HEAD:ozma-capability/src/signing.rs')}")
    print(f"controller_signing_source_sha256={hashlib.sha256(controller_source.read_bytes()).hexdigest()}")
    print(f"ozmaos_revision={os_snapshot[0]}")
    print(f"ozmaos_a6_test_blob={git(os_root, 'rev-parse', 'HEAD:core/ozmad/tests/controller_capability_a6_vector.rs')}")
    print(f"ozmaos_a6_vector_blob={git(os_root, 'rev-parse', 'HEAD:docs/test-vectors/controller-capability-ml-dsa-65-a6-v1.json')}")
    print(f"sdk_vector_sha256={hashlib.sha256(vector_bytes).hexdigest()}")
    source_commit_available = subprocess.run(
        ["git", "-C", str(controller), "cat-file", "-e", "89695df^{commit}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0
    print(f"controller_source_commit_89695df_available={str(source_commit_available).lower()}")

    build_root = args.build_root.resolve()
    controller_build = build_root / "controller"
    os_build = build_root / "ozmaos"
    for path in (controller_build, os_build):
        (path / "tmp").mkdir(parents=True, exist_ok=True)
        (path / "target").mkdir(parents=True, exist_ok=True)
    manifest = controller_build / "Cargo.toml"
    manifest.write_text(
        "[package]\nname = \"sdk-controller-a6-consumer-check\"\n"
        "version = \"0.0.0\"\nedition = \"2021\"\n\n"
        f"[dependencies]\nozma-capability = {{ path = {str(controller / 'ozma-capability')!r} }}\n"
        "serde_json = \"1\"\nsha2 = \"0.10\"\n\n"
        "[[test]]\nname = \"controller_capability_a6\"\n"
        f"path = {str(TEST)!r}\n"
    )
    controller_env = os.environ.copy()
    controller_env.update(
        {
            "OZMA_A6_VECTOR": str(VECTOR),
            "CARGO_TARGET_DIR": str(controller_build / "target"),
            "TMPDIR": str(controller_build / "tmp"),
            "CARGO_BUILD_JOBS": "1",
        }
    )
    controller_test = [
        "cargo",
        "test",
        "--offline",
        "--manifest-path",
        str(manifest),
        "--test",
        "controller_capability_a6",
    ]
    if run_locked(controller_test, controller_env):
        return 1
    assert_snapshot(controller, controller_snapshot)
    assert_snapshot(os_root, os_snapshot)

    os_env = os.environ.copy()
    os_env.update(
        {
            "CARGO_TARGET_DIR": str(os_build / "target"),
            "TMPDIR": str(os_build / "tmp"),
            "CARGO_BUILD_JOBS": "1",
        }
    )
    os_test_command = [
        "cargo",
        "test",
        "--offline",
        "--manifest-path",
        str(os_root / "core/ozmad/Cargo.toml"),
        "--test",
        "controller_capability_a6_vector",
    ]
    result = run_locked(os_test_command, os_env)
    assert_snapshot(controller, controller_snapshot)
    assert_snapshot(os_root, os_snapshot)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
