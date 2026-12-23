"""Transport-independent synchronization for per-principal layout settings.

The service accepts an authenticated session separately from the request. Session
credentials are deliberately never copied into or returned from wire payloads.
"""

from .program_settings import LayoutSettings


class LayoutSettingsService:
    """Strict request adapter around :class:`LayoutSettings`."""

    def __init__(self, settings):
        if not isinstance(settings, LayoutSettings):
            raise TypeError("settings must be a LayoutSettings instance")
        self.settings = settings

    def handle(self, session, request):
        if type(request) is not dict or type(request.get("op")) is not str:
            raise ValueError("invalid settings request")
        op = request["op"]
        if op == "read":
            if set(request) != {"op"}:
                raise ValueError("read request must contain only op")
            result = self.settings.read(session)
        elif op == "write":
            if set(request) != {"op", "layout", "expected_version"}:
                raise ValueError(
                    "write request requires op, layout, and expected_version"
                )
            result = self.settings.write(
                session, request["layout"], request["expected_version"]
            )
        else:
            raise ValueError("unsupported settings operation")
        return {"layout": result["layout"], "version": result["version"]}


class LayoutClient:
    """A small CAS client whose unsaved choice survives stale-write conflicts.

    ``exchange(request)`` is the caller-supplied transport function. The server
    session is managed by that transport and is not part of the request payload.
    """

    def __init__(self, exchange):
        if not callable(exchange):
            raise TypeError("exchange must be callable")
        self.exchange = exchange
        self.layout = "native"
        self.version = 0
        self.pending = None

    @staticmethod
    def _snapshot(response):
        if (
            type(response) is not dict
            or set(response) != {"layout", "version"}
            or type(response["layout"]) is not str
            or response["layout"] not in LayoutSettings._LAYOUTS
            or type(response["version"]) is not int
            or response["version"] < 0
        ):
            raise ValueError("invalid settings response")
        return response["layout"], response["version"]

    def refresh(self):
        layout, version = self._snapshot(self.exchange({"op": "read"}))
        if version < self.version:
            raise ValueError("obsolete layout response")
        self.layout, self.version = layout, version
        return {"layout": layout, "version": version}

    def resolve(self, *, keep_local):
        if self.pending is None or type(keep_local) != bool:
            raise ValueError("explicit conflict resolution required")
        remote = self.refresh()
        choice = self.pending
        self.pending = None
        return self.choose(choice) if keep_local else remote

    def choose(self, layout):
        if type(layout) is not str or layout not in LayoutSettings._LAYOUTS:
            raise ValueError("unsupported layout")
        # A choice already awaiting resolution must never be replaced implicitly.
        if self.pending is not None:
            raise ValueError("a layout choice is already pending")
        self.pending = layout
        try:
            result = self.exchange(
                {"op": "write", "layout": layout, "expected_version": self.version}
            )
            actual, version = self._snapshot(result)
            if actual != layout or version != self.version + 1:
                raise ValueError("incorrect write receipt")
        except ValueError as error:
            # A stale CAS leaves the choice intact and refreshes only the base.
            if "stale" not in str(error).lower():
                raise
            self.refresh()
            raise
        self.layout, self.version = actual, version
        self.pending = None
        return {"layout": actual, "version": version}
