"""Bounded, installation-pinned routing for independently credentialed sites."""

import re
import time
from .remote_provider import RemoteLedger


class RoutedLedger:
    def __init__(
        self, config_paths, pin, capacity, installation, *, policy="sticky", cooldown=0
    ):
        if (
            policy not in ("sticky", "preferred")
            or type(cooldown) is not int
            or not 0 <= cooldown <= 300
        ):
            raise ValueError("invalid routing policy")
        self.policy = policy
        self.cooldown = cooldown
        if (
            not isinstance(config_paths, (tuple, list))
            or not 1 <= len(config_paths) <= 8
            or not re.fullmatch("[0-9a-f]{64}", installation)
            or type(capacity) != int
            or not 1 <= capacity <= 1024
        ):
            raise ValueError("invalid provider route")
        self.pin, self.capacity, self.installation = pin, capacity, installation
        self._sites = [RemoteLedger(path, pin, capacity) for path in config_paths]
        self._active = 0
        self._retry = [0.0] * len(self._sites)
        self.capabilities()

    def _candidates(self):
        start = self._active if self.policy == "sticky" else 0
        for offset in range(len(self._sites)):
            index = (start + offset) % len(self._sites)
            site = self._sites[index]
            if self._retry[index] > time.monotonic():
                continue
            try:
                info = site.capabilities()
            except PermissionError:
                raise
            except OSError:
                self._retry[index] = time.monotonic() + self.cooldown
                continue
            if site.installation != self.installation:
                raise ValueError("incompatible provider installation")
            self._active = index
            self.remaining = site.remaining
            yield site, info

    def capabilities(self):
        for _, info in self._candidates():
            return info
        raise OSError("no active provider")

    def lookup(self, operation_id, *, descriptor):
        for site, _ in self._candidates():
            try:
                return site.lookup(operation_id, descriptor=descriptor)
            except PermissionError:
                raise
            except OSError:
                continue
        raise OSError("provider outcome unavailable")

    def _mutate(self, action, descriptor):
        for site, _ in self._candidates():
            try:
                return getattr(site, action)(descriptor)
            except PermissionError:
                raise
            except (OSError, ValueError):
                # Even a malformed reply can follow a committed operation.
                result = self.lookup(descriptor["id"], descriptor=descriptor)
                if result is None:
                    raise OSError("provider outcome uncertain")
                return result
        raise OSError("no active provider")

    def submit(self, descriptor):
        return self._mutate("submit", descriptor)

    def cancel(self, descriptor):
        return self._mutate("cancel", descriptor)
