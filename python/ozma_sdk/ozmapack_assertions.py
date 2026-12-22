# SPDX-License-Identifier: MIT
"""Offline Snap Store assertion verification.

Verification is intentionally delegated to the snapd assertions library. This
module does not invoke ``snap ack`` (which changes system trust state), enroll
keys, or contact the Store.
"""

from __future__ import annotations

import os
import json
import re
import subprocess
from pathlib import Path


def verify_snap_assertions(
    snap_path: str | os.PathLike[str],
    assertion_path: str | os.PathLike[str],
    *,
    expected_name: str,
    expected_snap_id: str,
    helper: str | os.PathLike[str] | None = None,
) -> dict:
    """Verify a local assertion chain and snap identity/digest/size.

    ``helper`` must be a trusted build of tools/snap-assertions. The verifier
    is fail-closed: absent helper, malformed input, or any verification error
    raises ``ValueError``. No assertion or system state is modified.
    """
    executable = Path(helper) if helper is not None else Path(
        os.environ.get("OZMAPACK_SNAP_ASSERTIONS", "")
    )
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError("offline snap assertion verifier is not configured")
    snap = Path(snap_path)
    assertions = Path(assertion_path)
    if not snap.is_file() or not assertions.is_file():
        raise ValueError("snap and assertion bundle must be regular files")
    try:
        result = subprocess.run(
            [str(executable), "--snap", str(snap), "--assertions", str(assertions),
             "--expected-name", expected_name, "--expected-snap-id", expected_snap_id],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("offline snap assertion verification failed") from exc
    if result.returncode != 0:
        raise ValueError("offline snap assertion verification failed")
    try:
        report = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("invalid assertion verifier JSON output") from exc
    if (not isinstance(report, dict) or set(report) !=
            {"name", "snap_id", "revision", "size", "sha3_384", "publisher"} or
            report.get("name") != expected_name or report.get("snap_id") != expected_snap_id or
            not isinstance(report.get("revision"), int) or isinstance(report.get("revision"), bool) or
            not isinstance(report.get("size"), int) or isinstance(report.get("size"), bool) or
            report['size'] != snap.stat().st_size or report['revision'] < 1 or
            not isinstance(report.get("publisher"), str) or not report['publisher'] or
            not isinstance(report.get("sha3_384"), str) or
            not re.fullmatch(r"[A-Za-z0-9_-]{64}", report["sha3_384"])):
        raise ValueError("invalid assertion verifier JSON output")
    return report
