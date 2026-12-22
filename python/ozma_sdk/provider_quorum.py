"""Explicit etcd v3 quorum mode. Decisions and owner epochs share one CAS domain."""

import argparse, hashlib, json, ssl, time
from pathlib import Path
from .delta_etcd import EtcdLeases
from .maintenance_provider import _canonical, _HEX64
from .provider_service import Server


class Quorum:
    def __init__(self, endpoints, installation, owner, epoch, *, context=None):
        if (
            not _HEX64.fullmatch(installation)
            or not _HEX64.fullmatch(owner)
            or type(epoch) is not int
            or not 1 <= epoch < 2**63
        ):
            raise ValueError("invalid identity")
        if not 1 <= len(endpoints) <= 7:
            raise ValueError("invalid gateway list")
        self.gateway = EtcdLeases(endpoints, context=context, timeout=2)
        self.installation = installation
        self.owner = owner
        self.epoch = epoch
        self.prefix = "/ozma/provider/v1/" + installation + "/"

    def _key(self, k):
        return self.gateway._b64(self.prefix + k)

    def _read(self, k):
        result = self.gateway._post("/v3/kv/range", dict(key=self._key(k)))
        if not result.get("header", {}).get("revision"):
            raise RuntimeError("invalid etcd response")
        if not result.get("kvs"):
            return None, 0
        item = result["kvs"][0]
        return json.loads(self.gateway._unb64(item["value"])), int(item["mod_revision"])

    def _commit(self, revision, changes):
        compare = [
            dict(key=self._key("state"), target="MOD", mod_revision=str(revision))
        ]
        puts = []
        for key, value in changes.items():
            if key != "state":
                compare.append(dict(key=self._key(key), target="VERSION", version="0"))
            puts.append(
                dict(
                    request_put=dict(
                        key=self._key(key), value=self.gateway._b64(_canonical(value))
                    )
                )
            )
        return (
            self.gateway._post(
                "/v3/kv/txn", dict(compare=compare, success=puts, failure=[])
            ).get("succeeded")
            is True
        )

    def activate(self, pin, capacity):
        if (
            not _HEX64.fullmatch(pin)
            or type(capacity) is not int
            or not 1 <= capacity <= 1024
        ):
            raise ValueError("invalid scope")
        state, rev = self._read("state")
        if state is None:
            if self.epoch != 1:
                raise ValueError("expected initial epoch")
            state = dict(pin=pin, capacity=capacity, used=0, epoch=0)
        if (
            state["pin"] != pin
            or state["capacity"] != capacity
            or state["epoch"] + 1 != self.epoch
        ):
            raise ValueError("stale promotion")
        state.update(owner=self.owner, epoch=self.epoch)
        if not self._commit(rev, {"state": state}):
            raise ValueError("lost promotion race")
        return state

    def _state(self, pin, capacity):
        state, rev = self._read("state")
        if not state or (
            state["owner"],
            state["epoch"],
            state["pin"],
            state["capacity"],
        ) != (self.owner, self.epoch, pin, capacity):
            raise PermissionError("inactive provider")
        return state, rev

    def remaining(self, pin, capacity):
        return capacity - self._state(pin, capacity)[0]["used"]

    def decide(self, d, action, capacity):
        if action not in ("lookup", "submit", "cancel"):
            raise ValueError("unknown action")
        key = "decisions/" + d["id"]
        for _ in range(4):
            state, rev = self._state(d["pin"], capacity)
            old, _ = self._read(key)
            if old:
                self._state(d["pin"], capacity)
                return (200, old["receipt"]) if old["descriptor"] == d else (409, None)
            if action == "lookup":
                return 204, None
            if state["used"] >= capacity:
                return 507, None
            cancel = action == "cancel"
            receipt = dict(
                schema="org.ozma.maintenance-cancellation/1"
                if cancel
                else "org.ozma.maintenance-receipt/1",
                provider="remote-ledger",
                id=d["id"],
                status="cancelled" if cancel else "accepted",
                reference=hashlib.sha256(_canonical(d).encode()).hexdigest(),
            )
            receipt["cancelledAtMs" if cancel else "acceptedAtMs"] = (
                time.time_ns() // 1000000
            )
            state["used"] += 1
            if self._commit(
                rev, {"state": state, key: dict(descriptor=d, receipt=receipt)}
            ):
                return 200, receipt
        raise RuntimeError("contention")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["activate", "serve"])
    p.add_argument("config", type=Path)
    p.add_argument("--port", type=int, default=18771)
    args = p.parse_args()
    cfg = json.loads(args.config.read_text())
    ctx = None
    if any(not e.startswith("http://127.0.0.1:") for e in cfg["endpoints"]):
        if not all(e.startswith("https://") for e in cfg["endpoints"]):
            p.error("HTTPS required")
        ctx = ssl.create_default_context(cafile=cfg["ca"])
        ctx.load_cert_chain(cfg["cert"], cfg["key"])
    q = Quorum(
        cfg["endpoints"], cfg["installation"], cfg["owner"], cfg["epoch"], context=ctx
    )
    if args.action == "activate":
        print(json.dumps(q.activate(cfg["pin"], cfg["capacity"])))
    else:
        q.remaining(cfg["pin"], cfg["capacity"])
        with Server(Path(cfg["ledger"]), args.port, quorum=q) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
