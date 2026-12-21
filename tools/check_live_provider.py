#!/usr/bin/env python3
"""Qualify a native live projection provider against a disposable delivery host."""

import argparse
import json
import os
from pathlib import Path
import resource
import statistics
import subprocess
import tempfile
import time
import uuid

from ozma_sdk.delivery import Host, admit, bundle, init


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))
    cpus = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpus[0]})


def _percentile(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * p + 0.999999))]


def qualify(provider):
    provider = Path(provider).resolve(strict=True)
    if not provider.is_file() or not os.access(provider, os.X_OK):
        raise ValueError("provider must be an executable absolute path")
    with tempfile.TemporaryDirectory(prefix="ozagia-live-") as tmp:
        root = Path(tmp) / "host"
        init(root, 10)
        apps = json.loads(
            (Path(__file__).parents[1] / "examples/delivery/draw.json").read_text()
        )
        image = Path(tmp) / "draw"
        info = bundle(image, apps)
        admit(root, image, info["pin"], ["draw"], ["alice"], capabilities=["draw"])
        dbpath = root / "host.sqlite"
        import sqlite3

        with Host(root, 0, projection_provider=provider):
            pass
        with sqlite3.connect(dbpath) as db:
            db.execute("INSERT INTO live_policy VALUES('alice',1,1,1)")
        timings = {"live": [], "edit": [], "control": []}
        points = []
        with Host(root, 0, projection_provider=provider):

            def invoke(operation, args):
                started = time.perf_counter()
                result = subprocess.run(
                    [str(provider), str(dbpath)],
                    input=json.dumps(
                        {
                            "user": "alice",
                            "pin": info["pin"],
                            "operation": operation,
                            "args": args,
                        }
                    ).encode(),
                    capture_output=True,
                    check=True,
                    timeout=5,
                    preexec_fn=_limits,
                )
                timings[operation].append((time.perf_counter() - started) * 1000)
                response = json.loads(result.stdout)
                assert response.get("status") == 200, response
                return response["body"]

            for _ in range(9):
                invoke("live", {})
            for i in range(10):
                live = invoke("live", {})
                point = invoke(
                    "edit",
                    {
                        "generation": live["generation"],
                        "request_id": uuid.uuid4().hex,
                        "expected": live["notes"]["version"],
                        "value": f"qualification-{i}",
                    },
                )["point"]
                points.append(point)
                current = invoke("live", {})
                item = next(x for x in current["items"] if x["id"] == point)
                invoke(
                    "control",
                    {
                        "generation": current["generation"],
                        "request_id": uuid.uuid4().hex,
                        "id": point,
                        "epoch": item["epoch"],
                        "expected": item["paused"],
                        "paused": True,
                    },
                )
            final = invoke("live", {})
            assert len(final["items"]) == 10, final
            assert all(x["paused"] for x in final["items"]), final
            from ozma_sdk.delta_ledger import Ledger

            Ledger(dbpath).impact(points[0])
        children = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        return {
            "provider": str(provider),
            "binary_size_bytes": provider.stat().st_size,
            "child_maxrss": children,
            "operations": {
                name: {
                    "count": len(samples),
                    "median_ms": statistics.median(samples),
                    "p95_ms": _percentile(samples, 0.95),
                }
                for name, samples in timings.items()
            },
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "provider", type=Path, help="absolute path to native provider executable"
    )
    args = parser.parse_args()
    if not args.provider.is_absolute():
        parser.error("provider path must be absolute")
    print(json.dumps(qualify(args.provider), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
