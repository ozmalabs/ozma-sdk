"""Opt-in, isolated qualification of a native provider on a Linux device.

This tool never reboots the machine.  ``prepare`` and ``verify`` are intended
to be run on opposite sides of an operator-controlled reboot.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import time
import platform

from check_native_provider import qualify, service
import subprocess, tempfile, hashlib
from ozma_sdk.remote_provider import RemoteLedger


MARKER = ".ozma-provider-device-qualification"


def filesystem(path):
    """Report the mounted filesystem that contains path, where Linux exposes it."""
    try:
        best = None
        target = str(path.resolve())
        for line in Path("/proc/mounts").read_text().splitlines():
            fields = line.split()
            mount = fields[1].replace("\\040", " ").replace("\\011", "\t")
            if target == mount or target.startswith(mount.rstrip("/") + "/"):
                if best is None or len(mount) > len(best[0]):
                    best = mount, fields[2]
        return {"mountPoint": best[0], "type": best[1]} if best else None
    except OSError:
        return None


def resource_limits():
    result = {}
    try:
        for line in Path("/proc/self/limits").read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 3:
                result[" ".join(fields[:-3])] = {
                    "soft": fields[-3],
                    "hard": fields[-2],
                    "units": fields[-1],
                }
    except OSError:
        pass
    return result


def identity(binary, directory, passes):
    return {
        "schema": "org.ozma.provider-device-qualification/1",
        "binary": str(binary),
        "binaryBytes": binary.stat().st_size,
        "binarySha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "passes": passes,
        "architecture": os.uname().machine,
        "directory": str(directory),
    }


def write_json(path, value):
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(
        os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def decisions(root, binary, create):
    path = root / "durable.sqlite"
    pin = "a" * 64
    if not create and not path.is_file():
        raise RuntimeError("missing pre-reboot ledger")
    auth = json.loads(
        subprocess.check_output(
            [binary, "provider", "issue", path, pin, "--ttl", "120", "--capacity", "8"]
        )
    )
    try:
        with (
            tempfile.TemporaryDirectory(dir=root) as tmp,
            service(binary, path) as (_, origin),
        ):
            cfg = Path(tmp) / "client"
            write_json(cfg, dict(origin=origin, secret=auth["secret"], pin=pin))
            client = RemoteLedger(cfg, pin, 8)
            client.capabilities()
            evidence = []
            for i in (1, 2):
                d = dict(
                    schema="org.ozma.maintenance-operation/1",
                    id=str(i) * 64,
                    operation="record-service-request",
                    provider="remote-ledger",
                    pin=pin,
                    evidence="accepted",
                    job=i,
                )
                receipt = (
                    (client.submit(d) if i == 1 else client.cancel(d))
                    if create
                    else client.lookup(d["id"], descriptor=d)
                )
                if not receipt or receipt["status"] != (
                    "accepted" if i == 1 else "cancelled"
                ):
                    raise RuntimeError("decision lost")
                evidence.append(receipt)
            return dict(installation=client.installation, receipts=evidence)
    finally:
        subprocess.run(
            [binary, "provider", "revoke", path, auth["handle"]],
            check=True,
            capture_output=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument(
        "--directory",
        required=True,
        type=Path,
        help="existing parent directory; data goes only in its dedicated child",
    )
    parser.add_argument("--passes", required=True, type=int)
    parser.add_argument(
        "--phase", required=True, choices=("run", "prepare", "verify", "endurance")
    )
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--require-arm", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("Linux is required")
    if not 1 <= args.passes <= 1024:
        parser.error("--passes must be 1..1024")
    if not 1 <= args.cycles <= 100:
        parser.error("--cycles must be 1..100")
    architecture = os.uname().machine.lower()
    if args.require_arm and architecture not in (
        "arm",
        "armv6l",
        "armv7l",
        "aarch64",
        "arm64",
    ):
        parser.error("--require-arm requested but this is not an ARM device")
    binary = args.binary.resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        parser.error("--binary must be an executable regular file")
    parent = args.directory.resolve(strict=True)
    if not parent.is_dir():
        parser.error("--directory must be an existing directory")
    root = parent / "ozma-provider-device-qualification"
    marker = root / MARKER
    if args.phase == "endurance":
        if root.exists():
            parser.error(f"refusing existing qualification directory: {root}")
        root.mkdir(mode=0o700)
        marker.write_text("isolated opt-in qualification\n")
        os.chmod(marker, 0o600)
        cycles = []
        try:
            for index in range(1, args.cycles + 1):
                cycle = root / f"cycle-{index:03d}"
                cycle.mkdir(mode=0o700)
                observation = qualify(binary, cycle, args.passes)
                cycles.append(observation)
                write_json(cycle / "result.json", observation)
            report = {
                "phase": "endurance",
                "status": "passed",
                **identity(binary, root, args.passes),
                "cycles": cycles,
                "cycleCount": len(cycles),
                "observedWrites": sum(c["writeBytes"] for c in cycles),
                "peakRssKiB": max(c["peakKiB"] for c in cycles),
                "recovered": sum(c["recovered"] for c in cycles),
                "architecture": architecture,
                "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "filesystem": filesystem(root),
            }
            write_json(root / "result.json", report)
            print(json.dumps(report, sort_keys=True))
        except Exception:
            raise
        return
    if args.phase in ("run", "prepare"):
        if root.exists():
            parser.error(f"refusing existing qualification directory: {root}")
        root.mkdir(mode=0o700)
        marker.write_text("isolated opt-in qualification\n")
        os.chmod(marker, 0o600)
    if args.phase == "run":
        try:
            result = qualify(binary, root, args.passes)
            report = {
                "phase": "run",
                "status": "passed",
                **identity(binary, root, args.passes),
                "filesystem": filesystem(root),
                "resourceLimits": resource_limits(),
                "qualification": result,
            }
            write_json(root / "result.json", report)
            print(json.dumps(report, sort_keys=True))
        except Exception:
            # Keep the marked, isolated directory for diagnosis; never clean user data.
            raise
        return

    if (
        root.is_symlink()
        or not root.is_dir()
        or root.stat().st_uid != os.geteuid()
        or root.stat().st_mode & 0o077
        or not marker.is_file()
    ):
        parser.error("no marked qualification directory; run prepare first")
    state_file = root / "reboot-state.json"
    current = identity(binary, root, args.passes)
    if args.phase == "prepare":
        if state_file.exists():
            parser.error("prepare state already exists; refusing to overwrite it")
        # Exercise and persist accepted decisions before the operator reboots.
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            result = qualify(binary, Path(tmp), args.passes)
        state = {
            "phase": "prepared",
            "identity": current,
            "qualification": result,
            "filesystem": filesystem(root),
            "resourceLimits": resource_limits(),
            "preparedAt": time.time(),
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "evidence": decisions(root, binary, True),
        }
        write_json(state_file, state)
        print(json.dumps(state, sort_keys=True))
        return

    if not state_file.is_file():
        parser.error("no prepared state to verify")
    state = json.loads(state_file.read_text())
    if state.get("phase") != "prepared" or state.get("identity") != current:
        parser.error(
            "prepared state does not match this binary, architecture, directory, or pass count"
        )
    if decisions(root, binary, False) != state["evidence"]:
        raise RuntimeError("original evidence changed")
    reboot = (
        state["boot"] != Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    )
    state.update(
        phase="verified" if reboot else "same-boot",
        verifiedAt=time.time(),
        rebootObserved=reboot,
    )
    if reboot:
        write_json(state_file, state)
    print(json.dumps(state, sort_keys=True))


if __name__ == "__main__":
    main()
