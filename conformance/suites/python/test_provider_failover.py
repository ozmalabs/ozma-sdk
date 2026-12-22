import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_provider_quorum import cluster
from ozma_sdk.provider_failover import Supervisor


def test_observed_expiry(tmp_path):
    with cluster(tmp_path) as (urls, _):
        pin = "a" * 64
        cfg = dict(
            endpoints=urls,
            installation="f" * 64,
            owner="1" * 64,
            epoch=1,
            pin=pin,
            capacity=8,
            failover=dict(expectedOwner="1" * 64, ttl=5),
        )
        first = Supervisor(cfg)
        first.q.activate(pin, 8)
        contenders = [Supervisor(dict(cfg, epoch=2, owner=str(i) * 64)) for i in (2, 3)]
        assert not contenders[0].candidate()
        first.renew()
        first.renew()
        for c in contenders:
            assert not c.candidate() and c.observed
        descriptor = dict(
            schema="org.ozma.maintenance-operation/1",
            id="e" * 64,
            operation="record-service-request",
            provider="remote-ledger",
            pin=pin,
            evidence="accepted",
            job=1,
        )
        receipt = first.q.decide(descriptor, "submit", 8)
        deadline = time.monotonic() + 15
        while first.q._read("liveness")[0] is not None:
            assert time.monotonic() < deadline
            time.sleep(0.1)
        assert not Supervisor(dict(cfg, epoch=2, owner="4" * 64)).candidate()

        def promote(c):
            try:
                return c.candidate()
            except PermissionError:
                return False

        with ThreadPoolExecutor(2) as pool:
            winners = list(pool.map(promote, contenders))
        assert sum(winners) == 1
        winner = contenders[winners.index(True)]
        winner.renew()
        assert winner.q.decide(descriptor, "lookup", 8) == receipt
        with pytest.raises(PermissionError):
            first.renew()


def test_native_process_takeover(tmp_path):
    import os, json, sys, subprocess, socket, select
    from test_provider_quorum import issue, operator_file, RemoteLedger, Quorum

    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    pin = "a" * 64
    with cluster(tmp_path) as (urls, _):
        q = Quorum(urls, "f" * 64, "1" * 64, 1)
        q.activate(pin, 8)
        children = []
        clients = []
        try:
            for i in (1, 2):
                ledger = tmp_path / f"ledger{i}"
                _, secret = issue(ledger, pin, 120, 8)
                cfg = dict(
                    endpoints=urls,
                    installation="f" * 64,
                    owner=str(i) * 64,
                    epoch=i,
                    pin=pin,
                    capacity=8,
                    ledger=str(ledger),
                    failover=dict(expectedOwner="1" * 64, ttl=5),
                )
                path = tmp_path / f"config{i}"
                path.write_text(json.dumps(cfg))
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "ozma_sdk.provider_failover",
                        path,
                        "--binary",
                        binary,
                        "--port",
                        str(port),
                    ],
                    stdout=subprocess.PIPE,
                )
                children.append(proc)
                clients.append(
                    RemoteLedger(
                        operator_file(
                            tmp_path / f"op{i}", f"http://127.0.0.1:{port}", secret, pin
                        ),
                        pin,
                        8,
                    )
                )
                if i == 1:
                    assert (
                        select.select([proc.stdout], [], [], 10)[0]
                        and proc.stdout.readline()
                    )
                    clients[0].capabilities()
            d = dict(
                schema="org.ozma.maintenance-operation/1",
                id="e" * 64,
                operation="record-service-request",
                provider="remote-ledger",
                pin=pin,
                evidence="accepted",
                job=1,
            )
            receipt = clients[0].submit(d)
            assert (
                select.select([proc.stdout], [], [], 10)[0]
                and proc.stdout.readline().strip() == b'{"standby":"armed"}'
            )
            children[0].terminate()
            children[0].wait(timeout=8)
            assert (
                select.select([proc.stdout], [], [], 20)[0] and proc.stdout.readline()
            )
            clients[1].capabilities()
            assert clients[1].lookup(d["id"], descriptor=d) == receipt
        finally:
            for child in children:
                child.terminate()
                child.wait(timeout=8)
