"""Conformance for bounded routed provider ledgers."""

import json
import threading

import pytest

from ozma_sdk.provider_routes import RoutedLedger
from ozma_sdk.provider_quorum import Quorum
from ozma_sdk.provider_service import Server, issue
from test_provider_quorum import cluster
from test_remote_dispatch import operator_file
from ozma_sdk.remote_provider import RemoteLedger


def _site(path, quorum, pin, capacity=8):
    _, secret = issue(path, pin, 120, capacity)
    server = Server(path, quorum=quorum)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    config = operator_file(path.with_suffix(".json"), server.origin, secret, pin)
    return server, thread, config


def _stop(server, thread):
    server.shutdown()
    thread.join()
    server.server_close()


def test_routes_preserve_uncertain_submit_and_promote(tmp_path, monkeypatch):
    pin, installation = "a" * 64, "b" * 64
    with cluster(tmp_path) as (urls, _):

        def authority(i, epoch):
            return Quorum([urls[i]], installation, str(i) * 64, epoch)

        first = authority(0, 1)
        first.activate(pin, 8)
        one = _site(tmp_path / "one", first, pin)
        successor = authority(1, 2)
        two = _site(tmp_path / "two", successor, pin)
        try:
            route = RoutedLedger([one[2], two[2]], pin, 8, installation)
            descriptor = dict(
                schema="org.ozma.maintenance-operation/1",
                id="e" * 64,
                operation="record-service-request",
                provider="remote-ledger",
                pin=pin,
                evidence="accepted",
                job=1,
            )
            original = RemoteLedger.submit
            calls = []

            def dropped(self, d):
                calls.append(d["id"])
                original(self, d)
                successor.activate(pin, 8)
                raise OSError("simulated dropped response")

            monkeypatch.setattr(RemoteLedger, "submit", dropped)
            # The second site resolves the already-committed descriptor; it
            # must not create a second decision or consume capacity again.
            receipt = route.submit(descriptor)
            assert receipt["status"] == "accepted"
            assert successor.remaining(pin, 8) == 7 and calls == [descriptor["id"]]
            other = dict(descriptor, id="f" * 64)
            assert route.cancel(other)["status"] == "cancelled"
            assert route.lookup(descriptor["id"], descriptor=descriptor) == receipt
        finally:
            _stop(one[0], one[1])
            _stop(two[0], two[1])

        promoted = authority(2, 3)
        promoted.activate(pin, 8)
        three = _site(tmp_path / "three", promoted, pin)
        try:
            # Old routes fail closed once their owner is no longer active.
            route2 = RoutedLedger([three[2]], pin, 8, installation)
            assert route2.capabilities()["provider"] == "remote-ledger"
            assert (
                route2.lookup(descriptor["id"], descriptor=descriptor)["status"]
                == "accepted"
            )
        finally:
            _stop(three[0], three[1])


def test_route_rejects_wrong_installation(tmp_path):
    pin = "a" * 64
    path = tmp_path / "site"
    _, secret = issue(path, pin, 120, 8)
    with Server(path) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        config = operator_file(tmp_path / "client.json", server.origin, secret, pin)
        try:
            with pytest.raises(ValueError, match="compatible"):
                RoutedLedger([config], pin, 8, "f" * 64)
        finally:
            server.shutdown()
            thread.join()


def test_native_route(tmp_path):
    from test_remote_dispatch import prepare, native_run
    import os

    if not os.getenv("OZMA_NATIVE_DELIVERY"):
        pytest.skip("native required")
    scope, pin = prepare(tmp_path)
    with cluster(tmp_path) as (urls, _):
        installation = "a" * 64
        first = Quorum(urls, installation, "1" * 64, 1)
        second = Quorum(urls, installation, "2" * 64, 2)
        first.activate(pin, 64)
        one = _site(tmp_path / "primary", first, pin, 64)
        two = _site(tmp_path / "backup", second, pin, 64)
        try:
            path = tmp_path / "route"
            path.touch(mode=0o600)
            path.write_text(
                json.dumps(
                    dict(
                        schema="org.ozma.provider-route/1",
                        installation=installation,
                        pin=pin,
                        sites=[str(one[2]), str(two[2])],
                    )
                )
            )
            second.activate(pin, 64)
            assert native_run(scope, path)[0]["receipt"]["status"] == "accepted"
            assert second.remaining(pin, 64) == 63
        finally:
            _stop(*one[:2])
            _stop(*two[:2])
