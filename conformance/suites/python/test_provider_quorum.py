"""Three disposable etcd members, two provider sites, no external operations."""

import json, os, shutil, socket, subprocess, time, threading, urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import pytest
from ozma_sdk.provider_quorum import Quorum
from ozma_sdk.provider_service import issue, Server
from ozma_sdk.remote_provider import RemoteLedger
from test_remote_dispatch import operator_file


@contextmanager
def cluster(root):
    binary = (
        os.getenv("OZMA_ETCD") or shutil.which("etcd") or pytest.skip("etcd required")
    )
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(6)]
        for s in sockets:
            s.bind(("127.0.0.1", 0))
        urls = [f"http://127.0.0.1:{s.getsockname()[1]}" for s in sockets]
    peers = urls[:3]
    clients = urls[3:]
    members = []
    try:
        for i in range(3):
            members.append(
                subprocess.Popen(
                    [
                        binary,
                        "--name",
                        f"n{i}",
                        "--data-dir",
                        root / f"n{i}",
                        "--listen-client-urls",
                        clients[i],
                        "--advertise-client-urls",
                        clients[i],
                        "--listen-peer-urls",
                        peers[i],
                        "--initial-advertise-peer-urls",
                        peers[i],
                        "--initial-cluster",
                        ",".join(f"n{k}={url}" for k, url in enumerate(peers)),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        deadline = time.monotonic() + 20
        for url in clients:
            while True:
                try:
                    with urllib.request.urlopen(url + "/health", timeout=1) as res:
                        if json.load(res)["health"] == "true":
                            break
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError("etcd failed to become healthy")
                time.sleep(0.1)
        yield clients, members
    finally:
        for m in members:
            m.kill()
            m.wait(timeout=5)


@contextmanager
def site(path, q, pin):
    _, secret = issue(path, pin, 120, 8)
    with Server(path, quorum=q) as server:
        t = threading.Thread(target=server.serve_forever, args=(0.02,))
        t.start()
        try:
            yield RemoteLedger(
                operator_file(path.with_suffix(".json"), server.origin, secret, pin),
                pin,
                8,
            )
        finally:
            server.shutdown()
            t.join()


def test_quorum(tmp_path):
    pin = "a" * 64
    installation = "b" * 64
    with cluster(tmp_path) as (urls, members):

        def authority(i, epoch):
            return Quorum([urls[i]], installation, str(i) * 64, epoch, context=None)

        first = authority(0, 1)
        first.activate(pin, 8)
        d = dict(
            schema="org.ozma.maintenance-operation/1",
            id="e" * 64,
            operation="record-service-request",
            provider="remote-ledger",
            pin=pin,
            evidence="accepted",
            job=1,
        )
        with site(tmp_path / "first", first, pin) as old:
            old.capabilities()
            receipt = old.submit(d)

            def promote(i):
                q = authority(i, 2)
                try:
                    q.activate(pin, 8)
                    return i
                except ValueError:
                    return None

            with ThreadPoolExecutor(2) as pool:
                winners = [i for i in pool.map(promote, [1, 2]) if i]
            assert len(winners) == 1
            with pytest.raises(OSError):
                old.submit(dict(d, id="f" * 64))
        winner = winners[0]
        q = authority(winner, 2)
        with site(tmp_path / "new", q, pin) as new:
            assert new.cancel(d) == receipt
            members[0].kill()
            members[0].wait()
            # A killed leader temporarily prevents linearizable reads. Wait for
            # a successful read from the surviving majority before writing.
            deadline = time.monotonic() + 20
            while True:
                try:
                    assert q.remaining(pin, 8) == 7
                    break
                except (OSError, RuntimeError):
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.1)
            other = dict(d, id="f" * 64)
            assert new.cancel(other)["status"] == "cancelled"
            assert new.submit(other)["status"] == "cancelled"
            with pytest.raises(OSError):
                new.submit(dict(other, job=99))
            assert q.remaining(pin, 8) == 6
            with pytest.raises(ValueError):
                q.activate(pin, 8)
            members[3 - winner].kill()
            members[3 - winner].wait()
            with pytest.raises((OSError, RuntimeError)):
                q.decide(dict(d, id="9" * 64), "submit", 8)


def test_native_client_quorum_continuity(tmp_path):
    from ozma_sdk.provider_replica import replicate
    from test_remote_dispatch import native_run, prepare

    binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip("native required")
    scope, pin = prepare(tmp_path)
    with cluster(tmp_path) as (urls, _):
        for epoch in (1, 2):
            owner = Quorum(urls, "b" * 64, str(epoch) * 64, epoch)
            owner.activate(pin, 64)
            ledger = tmp_path / f"site{epoch}"
            _, secret = issue(ledger, pin, 120, 64)
            with Server(ledger, quorum=owner) as server:
                thread = threading.Thread(target=server.serve_forever, args=(0.02,))
                thread.start()
                try:
                    cfg = operator_file(tmp_path / "client", server.origin, secret, pin)
                    jobs = native_run(scope, cfg)
                    if epoch == 1:
                        assert jobs[0]["receipt"]["status"] == "accepted"
                    else:
                        assert jobs == []
                    assert owner.remaining(pin, 64) == 63
                finally:
                    server.shutdown()
                    thread.join()
            with pytest.raises(ValueError):
                Server(ledger)
            with pytest.raises(ValueError):
                replicate(ledger, tmp_path / "copy")
            assert (
                subprocess.run([binary, "provider", "status", ledger]).returncode != 0
            )
