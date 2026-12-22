"""Opt-in, single-successor supervision of native quorum providers."""

import argparse, json, signal, ssl, subprocess, time, re, tempfile, os
from pathlib import Path
from .provider_quorum import Quorum


class Supervisor:
    def __init__(self, cfg):
        self.config = json.dumps(cfg).encode()
        if len(self.config) > 65536:
            raise ValueError("oversize site configuration")
        policy = cfg["failover"]
        self.ttl = policy["ttl"]
        self.expected = policy["expectedOwner"]
        if (
            type(self.ttl) != int
            or not 5 <= self.ttl <= 60
            or not re.fullmatch("[0-9a-f]{64}", self.expected)
        ):
            raise ValueError("invalid failover policy")
        self.pin = cfg["pin"]
        self.capacity = cfg["capacity"]
        self.observed = False
        self.lease = None
        if (
            not re.fullmatch("[0-9a-f]{64}", self.pin)
            or type(self.capacity) != int
            or not 1 <= self.capacity <= 1024
        ):
            raise ValueError("invalid scope")
        ctx = None
        if any(
            not endpoint.startswith("http://127.0.0.1:")
            for endpoint in cfg["endpoints"]
        ):
            if not all(
                endpoint.startswith("https://") for endpoint in cfg["endpoints"]
            ):
                raise ValueError("HTTPS required")
            ctx = ssl.create_default_context(cafile=cfg["ca"])
            ctx.load_cert_chain(cfg["cert"], cfg["key"])
        self.q = Quorum(
            cfg["endpoints"],
            cfg["installation"],
            cfg["owner"],
            cfg["epoch"],
            context=ctx,
        )

    def _transaction(self, rev, key, value, lease=None):
        q = self.q
        compare = [
            dict(key=q._key("state"), target="MOD", mod_revision=str(rev)),
            dict(key=q._key("liveness"), target="VERSION", version="0"),
        ]
        put = dict(
            key=q._key(key),
            value=q.gateway._b64(json.dumps(value, separators=(",", ":"))),
        )
        if lease:
            put["lease"] = lease
        result = q.gateway._post(
            "/v3/kv/txn",
            dict(compare=compare, success=[dict(request_put=put)], failure=[]),
        )
        return result.get("succeeded") is True

    def candidate(self):
        q = self.q
        state, rev = q._read("state")
        if (
            not state
            or (state["owner"], state["epoch"], state["pin"], state["capacity"])
            != (self.expected, q.epoch - 1, self.pin, self.capacity)
            or q.owner == self.expected
        ):
            raise PermissionError("unexpected predecessor")
        result = q.gateway._post("/v3/kv/range", dict(key=q._key("liveness")))
        if not result.get("header", {}).get("revision"):
            raise RuntimeError("missing revision")
        if result.get("kvs"):
            row = result["kvs"][0]
            live = json.loads(q.gateway._unb64(row["value"]))
            self.observed = (
                live == dict(owner=self.expected, epoch=q.epoch - 1, ttl=self.ttl)
                and int(row.get("lease", 0)) > 0
            )
            return False
        if not self.observed:
            return False
        # A missing key is meaningful only after observing this exact epoch live.
        # A renewed lease or any concurrent decision invalidates the transaction.
        state.update(owner=q.owner, epoch=q.epoch)
        return self._transaction(rev, "state", state)

    def renew(self):
        q = self.q
        _, rev = q._state(self.pin, self.capacity)
        if self.lease is None:
            self.lease = str(
                q.gateway._post("/v3/lease/grant", dict(TTL=str(self.ttl)))["ID"]
            )
            if not self._transaction(
                rev,
                "liveness",
                dict(owner=q.owner, epoch=q.epoch, ttl=self.ttl),
                self.lease,
            ):
                raise PermissionError("competing supervisor or changed state")
        result = q.gateway._post("/v3/lease/keepalive", dict(ID=self.lease))["result"]
        if str(result["ID"]) != self.lease or int(result.get("TTL", 0)) <= 0:
            raise PermissionError("lease lost")
        if q._read("liveness")[0] != dict(owner=q.owner, epoch=q.epoch, ttl=self.ttl):
            raise PermissionError("liveness changed")

    def run(self, binary, port):
        # Freeze the exact site and epoch used by both supervisor and child.
        with tempfile.TemporaryDirectory(prefix="ozma-site-") as directory:
            path = Path(directory) / "site.json"
            with os.fdopen(
                os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as f:
                f.write(self.config)
            return self._serve(binary, path, port)

    def _serve(self, binary, path, port):
        if self.q.owner != self.expected:
            while True:
                previous = self.observed
                if self.candidate():
                    break
                if self.observed and not previous:
                    print('{"standby":"armed"}', flush=True)
                time.sleep(1)
        self.renew()
        child = subprocess.Popen(
            [binary, "provider", "quorum", "serve", path, "--port", str(port)]
        )
        try:
            while True:
                try:
                    return child.wait(timeout=self.ttl / 3)
                except subprocess.TimeoutExpired:
                    self.renew()
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--binary", required=True, type=Path)
    p.add_argument("--port", required=True, type=int)
    args = p.parse_args()
    if not 1 <= args.port <= 65535:
        p.error("invalid port")

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    return Supervisor(json.loads(args.config.read_text())).run(
        args.binary.resolve(strict=True), args.port
    )


if __name__ == "__main__":
    raise SystemExit(main())
