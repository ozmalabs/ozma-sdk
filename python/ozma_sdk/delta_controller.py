# SPDX-License-Identifier: MIT
"""Observation-only Deployment watch loop. No repair authorization lives here."""

import time

from .delta_kube import WatchExpired


class Observer:
    def __init__(self, floor, notify, *, timeout_seconds=10):
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 300:
            raise ValueError('expected a bounded watch interval')
        self.floor, self.notify, self.timeout = floor, notify, timeout_seconds
        self.last = None

    def _sample(self):
        self.floor.sample()
        state = self.floor.ops.status()
        if self.last != state['status']:
            self.notify(state)
            self.last = state['status']
        return state['facts']['version']

    def cycle(self, stop):
        """Start from a fresh read. Treat watch events as hints, never as approval evidence."""
        version = self._sample()
        if stop.is_set():
            return
        try:
            for event in self.floor.client.watch(
                self.floor.namespace, self.floor.name, version=version, timeout_seconds=self.timeout
            ):
                if stop.is_set():
                    return
                if event['type'] != 'BOOKMARK':
                    self._sample()
        except WatchExpired:
            if not stop.is_set():
                self._sample()

    def run(self, stop, *, on_error):
        """Host-managed blocking loop with bounded backoff. Stop after current I/O returns."""
        delay = 1
        while not stop.is_set():
            start = time.monotonic()
            try:
                self.cycle(stop)
            except Exception as error:  # noqa: BLE001 - host decides whether to continue
                on_error(error)
                stop.wait(delay)
                delay = min(30, delay * 2)
            else:
                delay = 1
                stop.wait(max(0, 1 - (time.monotonic() - start)))
