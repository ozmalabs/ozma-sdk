# SPDX-License-Identifier: MIT
"""Background renewal for an etcd lease."""

import threading


class Renewing:
    """Keep a lease alive until context exit; ownership remains with the caller."""

    def __init__(self, leases, lease, ttl_ns):
        if type(ttl_ns) is not int or ttl_ns < 3:
            raise ValueError('expected ttl_ns of at least 3')
        self.leases = leases
        self.lease = lease
        self.ttl_ns = ttl_ns
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._error = None
        self._thread = None

    def __enter__(self):
        self._thread = threading.Thread(target=self._run, name='lease-renewal', daemon=True)
        self._thread.start()
        return self

    def _run(self):
        interval = max(self.ttl_ns // 3, 1) / 1_000_000_000
        while not self._stop.wait(interval):
            try:
                renewed = self.leases.renew(self.current(), self.ttl_ns // 3)
                if (renewed.scope, renewed.owner, renewed.fence, renewed.token) != (
                    self.lease.scope,
                    self.lease.owner,
                    self.lease.fence,
                    self.lease.token,
                ):
                    raise ValueError('lease grant identity changed during renewal')
                with self._lock:
                    self.lease = renewed
            except BaseException as exc:  # noqa: BLE001 - propagate thread failures through current()
                with self._lock:
                    self._error = exc
                return

    def current(self):
        with self._lock:
            if self._error is not None:
                raise self._error
            return self.lease

    def __exit__(self, exc_type, exc, traceback):
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        return False
