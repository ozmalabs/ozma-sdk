#!/usr/bin/env python3
"""Linux qualification benchmark for ozma_sdk.delivery (stdlib only).

Run from the repository root. The SDK source is loaded through PYTHONPATH=python.
Each catalog is initialized independently and served in a resource-limited child.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import base64
from concurrent.futures import ThreadPoolExecutor
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

COUNTS = (1, 10, 100, 1000)
WARMUPS = 5
REQUESTS = 50
MEMORY_LIMIT = 512 * 1024 * 1024


def child_limits() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    # The allowed set may be restricted by a container/cgroup; select an actually
    # available CPU rather than assuming CPU 0 is allowed.
    cpus = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpus[0]})


def read_proc(pid: int) -> tuple[int, float, int]:
    """Return RSS KiB, CPU seconds, and number of live descendants."""
    stat = Path(f"/proc/{pid}/stat").read_text()
    # comm is parenthesized and can itself contain spaces or parentheses.
    tail = stat[stat.rfind(")") + 2 :].split()
    # tail starts with field 3; utime/stime are fields 14/15 and RSS field 24.
    ticks = os.sysconf("SC_CLK_TCK")
    cpu = (int(tail[11]) + int(tail[12])) / ticks
    rss = int(tail[21]) * os.sysconf("SC_PAGE_SIZE") // 1024
    children = 0
    todo = [pid]
    while todo:
        parent = todo.pop()
        try:
            kids = Path(f"/proc/{parent}/task/{parent}/children").read_text().split()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        children += len(kids)
        todo.extend(int(kid) for kid in kids)
    return rss, cpu, children


def disk_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def request(url: str) -> tuple[float, dict]:
    start = time.perf_counter()
    with urllib.request.urlopen(url, timeout=10) as response:
        payload = json.load(response)
    return (time.perf_counter() - start) * 1000, payload


def terminate(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def benchmark(count: int, pythonpath: str) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"ozma-delivery-{count}-") as tmp:
        root = Path(tmp) / "catalog"
        env = os.environ.copy()
        env["MALLOC_ARENA_MAX"] = "1"
        env["PYTHONPATH"] = pythonpath + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        init = subprocess.run(
            [
                sys.executable,
                "-m",
                "ozma_sdk.delivery",
                "init",
                str(root),
                "--count",
                str(count),
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        if init.returncode:
            raise RuntimeError(
                f"init {count} failed ({init.returncode}): {init.stderr.strip()}"
            )

        started = time.perf_counter()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "ozma_sdk.delivery",
                "serve",
                str(root),
                "--port",
                "0",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            preexec_fn=child_limits,
        )
        try:
            # Startup is measured through the required flushed endpoint announcement.
            import selectors

            selector = selectors.DefaultSelector()
            assert proc.stdout is not None
            selector.register(proc.stdout, selectors.EVENT_READ)
            if not selector.select(30):
                raise TimeoutError(f"server startup timed out for count {count}")
            line = proc.stdout.readline()
            startup_ms = (time.perf_counter() - started) * 1000
            try:
                announcement = json.loads(line)
                url = announcement["url"].rstrip("/")
            except (ValueError, KeyError, TypeError) as exc:
                detail = proc.stderr.read(4096) if proc.stderr else ""
                raise RuntimeError(
                    f"invalid server announcement {line!r}: {detail}"
                ) from exc
            if not url.startswith("http://127.0.0.1:"):
                raise RuntimeError(f"unexpected server URL: {url}")

            # Wait for listener readiness without counting these probes as workload.
            deadline = time.monotonic() + 10
            while True:
                try:
                    with socket.create_connection(
                        ("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=0.2
                    ):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"server did not listen at {url}")
                    if proc.poll() is not None:
                        raise RuntimeError(
                            f"server exited during startup ({proc.returncode})"
                        )
                    time.sleep(0.02)

            idle_rss, _, idle_children = read_proc(proc.pid)
            endpoint = url + "/plan"
            for _ in range(WARMUPS):
                _, body = request(endpoint)
                if (
                    not isinstance(body, dict)
                    or not isinstance(body.get("app"), dict)
                    or body["app"].get("kind") != "calculator"
                ):
                    raise AssertionError(
                        f"/plan did not return calculator app: {body!r}"
                    )
            samples = []
            for _ in range(REQUESTS):
                elapsed, body = request(endpoint)
                if (
                    not isinstance(body, dict)
                    or not isinstance(body.get("app"), dict)
                    or body["app"].get("kind") != "calculator"
                ):
                    raise AssertionError(
                        f"/plan did not return calculator app: {body!r}"
                    )
                samples.append(elapsed)
            post_rss, cpu_seconds, children = read_proc(proc.pid)
            auth = json.loads((root / "accounts.json").read_text())

            def active(i):
                user = ["alice", "bob", "other.alice"][i % 3]
                token = base64.b64encode((user + ":" + auth[user]).encode()).decode()
                req = urllib.request.Request(
                    endpoint, headers={"Authorization": "Basic " + token}
                )
                elapsed, body = request(req)
                if body["principal"] != user:
                    raise AssertionError("wrong plan")
                return elapsed

            with ThreadPoolExecutor(max_workers=4) as pool:
                mixed = list(pool.map(active, range(60)))
            mixed_rss, _, _ = read_proc(proc.pid)
            return {
                "catalog_count": count,
                "startup_ms": round(startup_ms, 3),
                "p50_latency_ms": round(statistics.median(samples), 3),
                "p95_latency_ms": round(
                    sorted(samples)[int(0.95 * (len(samples) - 1))], 3
                ),
                "idle_rss_kib": idle_rss,
                "post_workload_rss_kib": post_rss,
                "cpu_seconds": round(cpu_seconds, 6),
                "server_child_process_count": children,
                "idle_children": idle_children,
                "mixed_post_rss_kib": mixed_rss,
                "mixed_p95_ms": round(sorted(mixed)[56], 3),
                "total_disk_bytes": disk_bytes(root),
            }
        finally:
            terminate(proc)


def main() -> int:
    global MEMORY_LIMIT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--memory-mib", type=int, choices=[128, 256, 512, 1024, 2048], default=512
    )
    parser.add_argument(
        "--counts",
        nargs="+",
        type=int,
        default=COUNTS,
        help="catalog sizes (default: 1 10 100 1000)",
    )
    args = parser.parse_args()
    MEMORY_LIMIT = args.memory_mib * 1024 * 1024
    if sys.platform != "linux" or not Path("/proc/self/stat").exists():
        parser.error("this benchmark requires Linux /proc and sched_setaffinity")
    if any(n < 1 for n in args.counts):
        parser.error("catalog counts must be positive")
    pythonpath = str(Path(__file__).resolve().parents[1] / "python")
    rows = [benchmark(n, pythonpath) for n in args.counts]
    print(json.dumps(rows, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
