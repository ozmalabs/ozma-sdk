"""One-shot guarded provider failback against disposable etcd."""

import json
import time

import pytest

from ozma_sdk.provider_failback import Failback
from ozma_sdk.provider_quorum import Quorum
from test_provider_quorum import cluster


def test_failback_requires_live_predecessor_and_transfers_atomically(tmp_path):
    pin, installation = "a" * 64, "b" * 64
    preferred, predecessor = "1" * 64, "2" * 64
    with cluster(tmp_path) as (urls, _):
        old = Quorum(urls, installation, predecessor, 1)
        old.activate(pin, 8)
        # A leased predecessor marker matching the normal supervisor format.
        lease = old.gateway._post("/v3/lease/grant", dict(TTL="20"))["ID"]
        old._commit(
            old._read("state")[1],
            {"liveness": dict(owner=predecessor, epoch=1, ttl=20)},
        )
        # Attach lease via etcd put, retaining the existing marker shape.
        old.gateway._post(
            "/v3/kv/put",
            dict(
                key=old._key("liveness"),
                value=old.gateway._b64(
                    json.dumps(dict(owner=predecessor, epoch=1, ttl=20))
                ),
                lease=str(lease),
            ),
        )
        new = Quorum(urls, installation, preferred, 2)
        calls = []
        coordinator = Failback(
            new,
            preferred_owner=preferred,
            predecessor_owner=predecessor,
            pin=pin,
            capacity=8,
            readiness=lambda owner: owner == preferred,
            operator_policy=lambda: calls.append("policy") or True,
            enabled=True,
        )
        assert not coordinator.poll()  # observes the live, leased predecessor
        descriptor = dict(
            schema="org.ozma.maintenance-operation/1",
            id="e" * 64,
            operation="record-service-request",
            provider="remote-ledger",
            pin=pin,
            evidence="accepted",
            job=1,
        )
        receipt = old.decide(descriptor, "submit", 8)
        time.sleep(1.01)
        assert not coordinator.poll()
        time.sleep(1.01)
        assert coordinator.poll()
        state, _ = new._read("state")
        assert (state["owner"], state["epoch"], state["pin"], state["capacity"]) == (
            preferred,
            2,
            pin,
            8,
        )
        assert new._read("liveness")[0] is None
        assert new.decide(descriptor, "lookup", 8) == receipt
        with pytest.raises(PermissionError):
            old.remaining(pin, 8)
        assert calls == ["policy"]
        assert not coordinator.poll()


def test_failback_denial_is_closed_and_requires_explicit_opt_in(tmp_path):
    with cluster(tmp_path) as (urls, _):
        q = Quorum(urls, "b" * 64, "1" * 64, 2)
        args = dict(
            quorum=q,
            preferred_owner="1" * 64,
            predecessor_owner="2" * 64,
            pin="a" * 64,
            capacity=8,
            readiness=lambda _owner: True,
            operator_policy=lambda: False,
        )
        with pytest.raises(PermissionError):
            Failback(**args)
        with pytest.raises(PermissionError, match="not enabled"):
            Failback(**args, enabled=False)


def test_failback_configuration_bounds_and_spacing(tmp_path):
    with cluster(tmp_path) as (urls, _):
        q = Quorum(urls, "b" * 64, "1" * 64, 2)
        base = dict(
            quorum=q,
            preferred_owner="1" * 64,
            predecessor_owner="2" * 64,
            pin="a" * 64,
            capacity=8,
            readiness=lambda _owner: True,
            operator_policy=lambda: True,
            enabled=True,
        )
        with pytest.raises(ValueError):
            Failback(**base, healthy_polls=2)
        with pytest.raises(ValueError):
            Failback(**base, interval=0.5)
        coordinator = Failback(**base)
        coordinator._last_poll = time.monotonic()
        with pytest.raises(RuntimeError, match="spaced"):
            coordinator.poll()


def test_changed_lease_fences_return(tmp_path):
    with cluster(tmp_path) as (urls, _):
        old = Quorum(urls, "b" * 64, "2" * 64, 1)
        old.activate("a" * 64, 8)
        q = Quorum(urls, "b" * 64, "1" * 64, 2)
        lease = old.gateway._post("/v3/lease/grant", dict(TTL="30"))["ID"]

        def refresh():
            old.gateway._post(
                "/v3/kv/put",
                dict(
                    key=old._key("liveness"),
                    value=old.gateway._b64(
                        json.dumps(dict(owner=old.owner, epoch=1, ttl=30))
                    ),
                    lease=str(lease),
                ),
            )
            return True

        refresh()
        candidate = Failback(
            q,
            preferred_owner=q.owner,
            predecessor_owner=old.owner,
            pin="a" * 64,
            capacity=8,
            readiness=lambda _: True,
            operator_policy=refresh,
            enabled=True,
        )
        for _ in range(2):
            assert not candidate.poll()
            time.sleep(1.01)
        with pytest.raises(PermissionError, match="lost failback race"):
            candidate.poll()
        assert (
            old.remaining("a" * 64, 8) == 8
            and old._read("liveness")[0]["owner"] == old.owner
        )
