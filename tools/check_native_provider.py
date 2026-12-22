"""Linux smoke test: measure an isolated native provider and restart it after SIGKILL."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from contextlib import contextmanager

from ozma_sdk.remote_provider import RemoteLedger


@contextmanager
def service(binary, database):
    with subprocess.Popen(
        [binary, "provider", "serve", database, "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            yield server, json.loads(server.stdout.readline())["origin"]
        finally:
            server.kill()
            server.wait(timeout=10)


def qualify(binary, root, passes):
    pin = "a" * 64
    database = root / "provider.sqlite"
    config = root / "client.json"
    issued = json.loads(
        subprocess.check_output(
            [
                binary,
                "provider",
                "issue",
                database,
                pin,
                "--ttl",
                "3600",
                "--capacity",
                "64",
            ]
        )
    )
    config.touch(mode=0o600)

    def client(origin):
        config.write_text(
            json.dumps(dict(origin=origin, pin=pin, secret=issued["secret"]))
        )
        remote = RemoteLedger(config, pin, 64)
        remote.capabilities()
        return remote

    decisions = {}
    with service(binary, database) as (server, origin):
        provider = client(origin)
        start = time.monotonic()
        for i in range(64 * passes):
            job = i % 64 + 1
            desc = dict(
                schema="org.ozma.maintenance-operation/1",
                operation="record-service-request",
                provider="remote-ledger",
                id=f"{job:064x}",
                pin=pin,
                job=job,
                evidence="accepted",
            )
            receipt = provider.submit(desc)
            if (
                decisions.setdefault(job, (desc, receipt)) != (desc, receipt)
                or provider.lookup(desc["id"], descriptor=desc) != receipt
            ):
                raise RuntimeError("inconsistent decision")
        elapsed = time.monotonic() - start
        proc = Path("/proc") / str(server.pid)
        metrics = dict(
            line.split(":", 1)
            for file in ("io", "status")
            for line in (proc / file).read_text().splitlines()
            if ":" in line
        )
        ticks = sum(map(int, (proc / "stat").read_text().split()[13:15]))
    with service(binary, database) as (_, origin):
        restarted = client(origin)
        if restarted.installation != provider.installation or restarted.remaining != 0:
            raise RuntimeError("lost provider state")
        for desc, receipt in decisions.values():
            if restarted.lookup(desc["id"], descriptor=desc) != receipt:
                raise RuntimeError("lost decision")
    return dict(
        architecture=os.uname().machine,
        requests=128 * passes,
        decisions=len(decisions),
        elapsedSeconds=elapsed,
        cpuSeconds=ticks / os.sysconf("SC_CLK_TCK"),
        peakKiB=int(metrics["VmHWM"].split()[0]),
        writeBytes=int(metrics["write_bytes"]),
        databaseBytes=database.stat().st_size,
        recovered=len(decisions),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--passes", type=int, default=4)
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    if not 1 <= args.passes <= 1024:
        parser.error("passes must be 1..1024")
    with tempfile.TemporaryDirectory(dir=args.directory) as tmp:
        print(json.dumps(qualify(args.binary.resolve(), Path(tmp), args.passes)))
