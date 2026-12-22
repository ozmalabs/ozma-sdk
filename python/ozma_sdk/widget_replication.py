"""Cooperative, same-principal synchronization for two connected private stores."""

import tempfile
import time
from pathlib import Path

from .widget_archive import _text
from .widget_sync import _hash, apply, export


class ReplicaPair:
    """One bounded exchange per tick. Hosts supply authenticated store handles."""

    def __init__(
        self,
        left,
        right,
        documents,
        *,
        authorize,
        conflict_dir,
        clock=time.monotonic,
        interval=5,
    ):
        if (left.principal, left.app_id) != (
            right.principal,
            right.app_id,
        ) or left.path.resolve() == right.path.resolve():
            raise ValueError("distinct stores in one scope required")
        if (
            not callable(authorize)
            or type(interval) is not int
            or not 1 <= interval <= 300
        ):
            raise ValueError("invalid replication policy")
        if type(documents) not in (tuple, list) or not 1 <= len(documents) <= 128:
            raise ValueError("bounded document list required")
        self.ids = tuple(_text(k, "document") for k in documents)
        if len(set(self.ids)) != len(self.ids):
            raise ValueError("duplicate document")
        self.stores = (left, right)
        self.authorize = authorize
        self.conflicts = Path(conflict_dir)
        self.clock = clock
        self.interval = interval
        self.next_tick = 0
        self.index = 0
        self.presence = {}

    def _check(self, action, side, key):
        store = self.stores[side]
        if self.authorize(store.principal, store.app_id, action, side, key) is not True:
            raise PermissionError("replication access denied")

    def heartbeat(self, side, key):
        if side not in (0, 1) or key not in self.ids:
            raise ValueError("invalid presence")
        self._check("announce", side, key)
        self.presence[side] = (key, self.clock() + 3 * self.interval)

    def present(self, side, key):
        if side not in (0, 1) or key not in self.ids:
            raise ValueError("invalid presence")
        self._check("observe", side, key)
        self._check("announce", 1 - side, key)
        active, expires = self.presence.get(1 - side, (None, 0))
        return active == key and self.clock() < expires

    def tick(self, *, connected=True):
        if connected is not True:
            return "offline"
        now = self.clock()
        if now < self.next_tick:
            return "idle"
        self.next_tick = now + self.interval
        key = self.ids[self.index]
        self.index = (self.index + 1) % len(self.ids)
        for side in (0, 1):
            self._check("inspect", side, key)
        snapshots = [store.load(key) for store in self.stores]
        if snapshots[0] == snapshots[1]:
            return "current"
        versions = [s["version"] if s else 0 for s in snapshots]
        if versions[0] == versions[1]:
            return "conflict"
        src = int(versions[1] > versions[0])
        dst = 1 - src
        base = snapshots[dst]
        if base and versions[src] != versions[dst] + 1:
            return "history-required"
        source, target = self.stores[src], self.stores[dst]
        # A snapshot import cannot append a reversible history entry.
        for store in self.stores:
            if (
                store.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='widget_history'"
                ).fetchone()
                and store.db.execute(
                    "SELECT 1 FROM widget_history WHERE document_id=?", (key,)
                ).fetchone()
            ):
                return "history-required"
        if base:
            predecessor = source.db.execute(
                "SELECT predecessor FROM documents WHERE id=?", (key,)
            ).fetchone()[0]
            if predecessor != _hash(base["model"]):
                return "conflict"
        self._check("export", src, key)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transfer.ozro"
            pin = export(source, path, bases={key: base}, authorize=True)
            self._check("import", dst, key)
            if source.load(key) != snapshots[src] or target.load(key) != base:
                return "changed"
            expected = {
                key: {
                    "version": versions[dst],
                    "hash": _hash(base["model"]) if base else None,
                }
            }
            apply(
                target,
                path,
                pin=pin,
                expected_bases=expected,
                authorize=True,
                conflict_dir=self.conflicts,
            )
        return "applied"
