"""Explicit opt-in, one-shot return to a configured preferred provider."""

import json
import re
import time

from .provider_quorum import Quorum


class Failback:
    """Coordinate a guarded failback without bypassing provider quorum state.

    Call ``poll`` at intervals of at least one second. A failback can only be
    attempted once, after ``healthy_polls`` consecutive successful readiness
    checks, and the operator policy callback is evaluated immediately before
    the atomic etcd transaction.
    """

    def __init__(
        self,
        quorum,
        *,
        preferred_owner,
        predecessor_owner,
        pin,
        capacity,
        healthy_polls=3,
        readiness,
        operator_policy,
        enabled=False,
        interval=1.0,
    ):
        if enabled is not True:
            raise PermissionError("failback is not enabled")
        if not isinstance(quorum, Quorum):
            raise TypeError("quorum must be a Quorum")
        if (
            not re.fullmatch(r"[0-9a-f]{64}", preferred_owner)
            or not re.fullmatch(r"[0-9a-f]{64}", predecessor_owner)
            or preferred_owner == predecessor_owner
        ):
            raise ValueError("invalid configured owners")
        if (
            not re.fullmatch(r"[0-9a-f]{64}", pin)
            or type(capacity) is not int
            or not 1 <= capacity <= 1024
        ):
            raise ValueError("invalid scope")
        if type(healthy_polls) is not int or not 3 <= healthy_polls <= 60:
            raise ValueError("healthy_polls must be between 3 and 60")
        if type(interval) not in (float, int) or not 1 <= interval <= 60:
            raise ValueError("poll interval must be at least one second")
        if not callable(readiness) or not callable(operator_policy):
            raise ValueError("readiness and operator policy callbacks are required")
        if quorum.owner != preferred_owner or quorum.epoch < 2:
            raise ValueError("quorum must be configured for the preferred successor")
        self.q = quorum
        self.preferred_owner = preferred_owner
        self.predecessor_owner = predecessor_owner
        self.pin = pin
        self.capacity = capacity
        self.healthy_polls = healthy_polls
        self.readiness = readiness
        self.operator_policy = operator_policy
        self.interval = interval
        self._count = 0
        self._last_poll = None
        self._observed_live = False
        self._live_revision = None
        self._done = False

    def poll(self):
        """Return True only when this call atomically completes failback."""
        if self._done:
            return False
        now = time.monotonic()
        if self._last_poll is not None and now - self._last_poll < self.interval:
            raise RuntimeError(
                "failback polls must be spaced by the configured interval"
            )
        self._last_poll = now
        q = self.q
        state, state_rev = q._read("state")
        if not state or (
            state.get("owner"),
            state.get("epoch") + 1,
            state.get("pin"),
            state.get("capacity"),
        ) != (self.predecessor_owner, q.epoch, self.pin, self.capacity):
            self._count = 0
            raise PermissionError("unexpected predecessor state")
        result = q.gateway._post("/v3/kv/range", dict(key=q._key("liveness")))
        if not result.get("header", {}).get("revision"):
            self._count = 0
            raise RuntimeError("invalid etcd response")
        rows = result.get("kvs", [])
        if rows:
            row = rows[0]
            try:
                live = json.loads(q.gateway._unb64(row["value"]))
                valid = (live.get("owner"), live.get("epoch")) == (
                    self.predecessor_owner,
                    q.epoch - 1,
                )
                leased = int(row.get("lease", 0)) > 0
            except (ValueError, TypeError, KeyError, AttributeError):
                valid = leased = False
            self._observed_live = valid and leased
            if not self._observed_live:
                self._count = 0
                self._live_revision = None
                return False
            revision = int(row.get("mod_revision", 0))
            if revision <= 0:
                raise ValueError("invalid liveness revision")
            if revision != self._live_revision:
                self._count = 0
            self._live_revision = revision
        else:
            self._live_revision = None
            self._count = 0
            return False
        try:
            ready = self.readiness(self.preferred_owner)
        except Exception:
            ready = False
        if ready is not True:
            self._count = 0
            return False
        self._count += 1
        if self._count < self.healthy_polls:
            return False
        # Re-read immediately before policy and compare both exact revisions.
        latest, latest_rev = q._read("state")
        live_result = q.gateway._post("/v3/kv/range", dict(key=q._key("liveness")))
        if latest_rev != state_rev or latest != state or live_result.get("kvs") != rows:
            self._count = 0
            raise PermissionError("state or liveness changed during failback")
        try:
            permitted = self.operator_policy()
        except Exception:
            permitted = False
        if permitted is not True:
            self._count = 0
            raise PermissionError("operator policy denied failback")
        state.update(owner=self.preferred_owner, epoch=q.epoch)
        # Both the exact state revision and exact predecessor lease-backed key
        # revision are compared. Deletion and state transfer are one txn.
        tx = q.gateway._post(
            "/v3/kv/txn",
            dict(
                compare=[
                    dict(
                        key=q._key("state"), target="MOD", mod_revision=str(state_rev)
                    ),
                    dict(
                        key=q._key("liveness"),
                        target="MOD",
                        mod_revision=str(self._live_revision),
                    ),
                ],
                success=[
                    dict(
                        request_put=dict(
                            key=q._key("state"),
                            value=q.gateway._b64(
                                json.dumps(state, separators=(",", ":"))
                            ),
                        )
                    ),
                    dict(request_delete_range=dict(key=q._key("liveness"))),
                ],
                failure=[],
            ),
        )
        if tx.get("succeeded") is not True:
            self._count = 0
            raise PermissionError("lost failback race")
        self._done = True
        return True


def main():
    import argparse, hashlib, os, socket, sqlite3, stat
    from pathlib import Path
    from .provider_failover import Supervisor

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--approve", required=True)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    binary = args.binary.resolve(strict=True)

    def approved():
        with os.fdopen(
            os.open(args.config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as stream:
            info = os.fstat(stream.fileno())
            raw = stream.read(65537)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o077
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or len(raw) > 65536
            or hashlib.sha256(raw).hexdigest() != args.approve
        ):
            raise PermissionError("unapproved failback config")
        return json.loads(raw)

    cfg = approved()
    policy = cfg.pop("failback")
    site = Supervisor(cfg)
    if site.expected != site.q.owner:
        raise ValueError("expectedOwner must be preferred owner on restart")

    def ready(owner):
        from contextlib import closing

        ledger = Path(cfg["ledger"])
        meta = ledger.lstat()
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_mode & 0o077
            or meta.st_nlink != 1
            or meta.st_uid != os.geteuid()
            or not os.access(binary, os.X_OK)
        ):
            return False
        with socket.socket() as s:
            s.bind(("127.0.0.1", args.port))
        with closing(
            sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            if (
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name IN ('provider_owner','provider_handoff')"
                ).fetchone()
                or db.execute("SELECT 1 FROM maintenance_requests LIMIT 1").fetchone()
            ):
                return False
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='provider_quorum'"
            ).fetchone() and db.execute("SELECT * FROM provider_quorum").fetchall() != [
                (site.q.installation, owner)
            ]:
                return False
            return bool(
                db.execute(
                    "SELECT 1 FROM provider_credentials WHERE pin=? AND capacity=? AND expires>unixepoch()+? AND length(digest)=64",
                    (site.pin, site.capacity, site.ttl),
                ).fetchone()
            )

    coordinator = Failback(
        site.q,
        preferred_owner=site.q.owner,
        predecessor_owner=policy["predecessor"],
        pin=site.pin,
        capacity=site.capacity,
        healthy_polls=policy["healthyPolls"],
        enabled=policy["enabled"],
        readiness=ready,
        operator_policy=lambda: approved() == dict(cfg, failback=policy),
    )
    while not coordinator.poll():
        time.sleep(1)
    import signal

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    return site.run(binary, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
