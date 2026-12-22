"""Operator-owned routing for transient workspace readings."""

import http.client
import json
import os
import stat
import threading
from pathlib import Path

from .workspace_peer import WorkspacePeer


class ReadingRoutes:
    def __init__(self, root, config):
        self.routes = {}
        self.slots = threading.BoundedSemaphore(2)
        if config is None:
            return
        data = json.loads(config.read_text())
        if (
            not isinstance(data, dict)
            or set(data) != {"schema", "routes"}
            or data["schema"] != "org.ozma.workspace-routes/1"
            or not isinstance(data["routes"], list)
            or not 1 <= len(data["routes"]) <= 64
        ):
            raise ValueError("invalid workspace routes")
        for route in data["routes"]:
            if not isinstance(route, dict) or set(route) != {
                "principal",
                "workspace",
                "surface",
                "binding",
                "origin",
                "tokenFile",
                "maxBytes",
                "pin",
            }:
                raise ValueError("invalid reading route")
            key = (route["principal"], route["workspace"], route["surface"])
            if key in self.routes:
                raise ValueError("only one remote binding per target")
            secret = config.parent / Path(route["tokenFile"])
            with os.fdopen(
                os.open(secret, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "r"
            ) as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_mode & 0o077
                    or info.st_size > 128
                ):
                    raise ValueError("reading token requires a private regular file")
                token = stream.read(128).strip()
            peer = WorkspacePeer(
                root,
                route["origin"],
                key[0],
                None,
                key[1],
                key[2],
                route["binding"],
                token=token,
                max_bytes=route["maxBytes"],
                timeout=2,
            )
            if peer.pin != route["pin"]:
                raise ValueError("route package mismatch")
            self.routes[key] = (peer, threading.Lock())

    def fetch(self, key, pin):
        peer, lock = self.routes[key]
        if not self.slots.acquire(blocking=False):
            return None
        try:
            if peer.pin != pin or not lock.acquire(timeout=0.5):
                return None
            try:
                reading = peer.refresh()
                return (reading, peer.cursor)
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                http.client.HTTPException,
                RecursionError,
            ):
                return None
            finally:
                lock.release()
        finally:
            self.slots.release()

    def close(self):
        for peer, _ in self.routes.values():
            peer.close()
