"""Read one transient workspace binding from an operator-selected delivery origin."""

import base64
import http.client
import json
import re
import socket
import threading
from contextlib import closing
from urllib.parse import urlencode, urlsplit

from .delivery import Image, connect, identifier, workspace_children
from .delivery_intent import valid_amount, valid_measure
from .ozmads_quantity import checked_observation, timed


class BindingScope:
    def __init__(self, root, principal, workspace, surface, binding):
        self.root = root
        self.principal = identifier(principal)
        self.workspace = identifier(workspace)
        self.surface = identifier(surface)
        self.binding = identifier(binding)
        with closing(connect(root)) as db:
            row = db.execute(
                "SELECT pin,resource FROM apps WHERE id=? AND kind='workspace'",
                (workspace,),
            ).fetchone()
            if not row:
                raise PermissionError("workspace not admitted")
            self.pin, key = row
            with Image(root / (self.pin + ".ozro"), pin=self.pin) as image:
                resource = image.resolve(key)
                app = json.loads(resource.read(0, resource.size))
                if app["id"] != workspace:
                    raise PermissionError("workspace mismatch")
                children = workspace_children(image, app)
                composition = app["composition"]
                self.incident_local = any(
                    "incident" in item and binding in (item["id"], item["input"])
                    for item in composition.get("bindings", [])
                )
                b = next(
                    (
                        b
                        for b in composition.get("bindings", [])
                        if b["id"] == binding and surface in b["targets"]
                    ),
                    None,
                )
                if not b:
                    raise ValueError("unknown binding")
                self.contract = composition.get("dataRevision")
                self.role = next(
                    child["surface"]
                    for resource, child in children
                    if resource == f"surface:{workspace}:{b['source']}"
                )
                self.offer = dict(
                    id=binding,
                    source=b["source"],
                    type=b["type"],
                    measure=b.get("measure"),
                )
                self._members = {m["id"]: m["target"] for m in composition["members"]}
                self.revision = image.resolve(f"surface:{workspace}:{surface}").revision
                self._prefer_watch = composition.get("watchReadings") == "prefer-owner"
        self.authorize()

    def authorize(self):
        with closing(connect(self.root)) as db:
            db.execute("BEGIN")
            for app, kind, resource in [
                (self.workspace, "workspace", "app:" + self.workspace)
            ] + [
                (self._members[s], "document", f"surface:{self.workspace}:{s}")
                for s in (self.surface, self.offer["source"])
            ]:
                if not db.execute(
                    "SELECT 1 FROM apps JOIN grants ON id=app WHERE name=? AND id=? AND kind=? AND capability=? AND pin=? AND resource=?",
                    (self.principal, app, kind, kind, self.pin, resource),
                ).fetchone():
                    raise PermissionError("local grant or pin changed")


class WorkspacePeer:
    """Single reader. The operator supplies credentials separately from the package."""

    def __init__(
        self,
        root,
        origin,
        principal,
        password,
        workspace,
        surface,
        binding,
        *,
        max_bytes=8192,
        token=None,
        timeout=16,
        provider=None,
    ):
        endpoint = urlsplit(origin)
        if (
            not endpoint.hostname
            or endpoint.username is not None
            or endpoint.path not in ("", "/")
            or endpoint.query
            or endpoint.fragment
            or not (
                endpoint.scheme == "https"
                or (
                    endpoint.scheme == "http"
                    and endpoint.hostname in ("127.0.0.1", "::1")
                )
            )
        ):
            raise ValueError("expected HTTPS origin or loopback HTTP")
        if type(max_bytes) is not int or not 1 <= max_bytes <= 65536:
            raise ValueError("invalid response budget")
        self.endpoint = endpoint
        self.max_bytes = max_bytes
        if type(timeout) is not int or not 1 <= timeout <= 16:
            raise ValueError("invalid peer timeout")
        self.timeout = timeout
        if password is None and token is None:
            raise ValueError("credential required")
        if token is not None and (
            password is not None or not re.fullmatch("[A-Za-z0-9_-]{43}", token)
        ):
            raise ValueError("use one credential")
        self._delegated = token is not None
        self._auth = (
            "Bearer " + token
            if self._delegated
            else (
                "Basic " + base64.b64encode(f"{principal}:{password}".encode()).decode()
            )
        )
        self._lock = threading.Lock()
        self._reader = threading.Lock()
        self._connection = None
        self._closed = False
        self._clear()
        self._scope = BindingScope(root, principal, workspace, surface, binding)
        self.principal, self.workspace, self.surface, self.binding = (
            principal,
            workspace,
            surface,
            binding,
        )
        self.pin, self.revision, self.offer = (
            self._scope.pin,
            self._scope.revision,
            self._scope.offer,
        )
        self._prefer_watch = self._scope._prefer_watch
        self._members = self._scope._members
        self._remote_pin = self.pin
        self._remote_binding = binding
        self._remote_offer = self.offer
        if provider is not None:
            if (
                not self._delegated
                or not isinstance(provider, dict)
                or set(provider) != {"workspace", "surface", "binding", "pin"}
            ):
                raise ValueError("expected a pinned delegated provider")
            self.workspace = identifier(provider["workspace"])
            self.surface = identifier(provider["surface"])
            self._remote_binding = identifier(provider["binding"])
            self._remote_pin = provider["pin"]
            if not isinstance(self._remote_pin, str) or not re.fullmatch(
                "[0-9a-f]{64}", self._remote_pin
            ):
                raise ValueError("invalid provider pin")
            with Image(
                root / (self._remote_pin + ".ozro"), pin=self._remote_pin
            ) as image:
                manifest = image.resolve("app:" + self.workspace)
                if manifest.size > 65536:
                    raise ValueError("oversize provider manifest")
                app = json.loads(manifest.read(0, manifest.size))
                children = workspace_children(image, app)
                comp = app["composition"]
                remote = next(
                    (
                        b
                        for b in comp.get("bindings", [])
                        if b["id"] == self._remote_binding
                        and self.surface in b["targets"]
                    ),
                    None,
                )
                if (
                    app["id"] != self.workspace
                    or not self._scope.contract
                    or comp.get("dataRevision") != self._scope.contract
                    or not remote
                    or remote["type"] != self.offer["type"]
                    or self.offer["type"] not in ("integer", "money", "quantity")
                    or remote["measure"] != self.offer["measure"]
                    or not any(
                        key == f"surface:{self.workspace}:{remote['source']}"
                        and child["surface"] == self._scope.role
                        for key, child in children
                    )
                ):
                    raise ValueError("incompatible remote measure")
                self._remote_offer = dict(
                    self.offer, id=self._remote_binding, source=remote["source"]
                )
                self._members = {m["id"]: m["target"] for m in comp["members"]}
                self.revision = image.resolve(
                    f"surface:{self.workspace}:{self.surface}"
                ).revision

    def _authorize(self):
        self._scope.authorize()

    def _clear(self):
        self.reading = None
        self.cursor = None
        self.watch = False
        self._discovered = False

    def close(self):
        with self._lock:
            self._closed = True
            self._auth = None
            self._clear()
            conn = self._connection
            if conn and conn.sock:
                try:
                    conn.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def _get(self, **params):
        url = "/plan?" + urlencode(
            dict(app=self.workspace, surface=self.surface, **params)
        )
        cls = (
            http.client.HTTPSConnection
            if self.endpoint.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = cls(self.endpoint.hostname, self.endpoint.port, timeout=self.timeout)
        with self._lock:
            if self._closed:
                raise RuntimeError("closed subscription")
            self._connection = conn
        try:
            conn.request(
                "GET",
                url,
                headers={"Authorization": self._auth, "Accept": "application/json"},
            )
            response = conn.getresponse()
            if response.status in (401, 403):
                raise PermissionError("remote grant denied")
            if response.status == 204 and self.cursor and params["view"] == "readings":
                return None
            if (
                response.status != 200
                or response.headers.get_content_type() != "application/json"
            ):
                raise ValueError("invalid peer response")
            raw = response.read(self.max_bytes + 1)
            if len(raw) > self.max_bytes:
                raise ValueError("response budget exceeded")
            data = json.loads(raw)
            if not isinstance(data, dict) or any(
                data.get(k) != v
                for k, v in dict(
                    principal=self.principal,
                    pin=self._remote_pin,
                    app=self._members[self.surface],
                    revision=self.revision,
                ).items()
            ):
                raise PermissionError("peer identity mismatch")
            return data
        finally:
            conn.close()
            with self._lock:
                self._connection = None

    def refresh(self, *, wait=False):
        """Return the latest reading, retaining a cursor only with a valid in-memory result."""
        if not self._reader.acquire(blocking=False):
            raise RuntimeError("refresh already pending")
        try:
            return self._refresh(wait)
        finally:
            self._reader.release()

    def _refresh(self, wait):
        try:
            self._authorize()
            if not self._discovered:
                info = self._get(
                    view="offers",
                    **({"binding": self._remote_binding} if self._delegated else {}),
                )
                if (
                    info.get("schema") != "org.ozma.workspace-offers/1"
                    or info.get("workspace") != self.workspace
                    or info.get("surface") != self.surface
                    or info.get("access") != "read"
                    or info.get("storage") != "transient"
                    or not isinstance(info.get("offers"), list)
                    or info["offers"].count(self._remote_offer) != 1
                ):
                    raise PermissionError("no qualifying offer")
                with self._lock:
                    if self._closed:
                        raise RuntimeError("closed subscription")
                    self.watch = self._prefer_watch and info.get("watch") is True
                    self._discovered = True
            data = self._get(
                view="readings",
                binding=self._remote_binding,
                since=self.cursor or "initial",
                watch=int(wait and self.watch),
            )
            self._authorize()
            with self._lock:
                if self._closed:
                    raise RuntimeError("closed subscription")
                if data is not None:
                    if not re.fullmatch("[a-f0-9]{64}", data.get("cursor", "")):
                        raise ValueError("invalid cursor")
                    (reading,) = data["readings"]
                    value = reading["value"]
                    measure = self.offer["measure"]
                    statistic = (
                        measure.get("statistic") if isinstance(measure, dict) else None
                    )
                    if (
                        isinstance(measure, dict)
                        and measure.get("statistic") == "outside-count"
                        and value is not None
                    ):
                        limit = (
                            reading.get("sampleCount")
                            if "window" in measure
                            else measure["retention"]
                        )
                        if (
                            type(limit) is not int
                            or not isinstance(value, str)
                            or not re.fullmatch("0|[1-9][0-9]{0,2}", value)
                            or int(value) > limit
                        ):
                            raise ValueError("invalid exception count")
                    if (
                        reading["id"] != self._remote_binding
                        or reading["source"] != self._remote_offer["source"]
                        or reading.get("type", "literal-text") != self.offer["type"]
                        or reading.get("measure") != self.offer["measure"]
                        or (
                            self.offer["type"] in ("money", "quantity")
                            and (
                                not valid_measure(
                                    self.offer["type"], reading["measure"]
                                )
                                or (
                                    value is not None
                                    and statistic
                                    not in ("outside-count", "sustained-outside")
                                    and not valid_amount(value, self.offer["measure"])
                                )
                            )
                        )
                        or type(reading["version"]) is not int
                        or reading["version"] < 0
                        or (
                            value is not None
                            and not (
                                type(value) is int and value >= 0
                                if self.offer["type"] == "integer"
                                else type(value) is bool
                                if statistic == "sustained-outside"
                                else isinstance(value, str)
                                and len(value.encode()) <= 512
                            )
                        )
                    ):
                        raise ValueError("invalid reading")
                    self.reading = {
                        **self.offer,
                        "value": value,
                        "version": reading["version"],
                    }
                    self.cursor = data["cursor"]
                    if timed(self.offer["measure"]) and value is not None:
                        stamp = checked_observation(self.offer["measure"], reading)
                        if not stamp:
                            raise ValueError("invalid observation")
                        self.reading.update(stamp)
                if (
                    timed(self.offer["measure"])
                    and self.reading["value"] is not None
                    and not checked_observation(self.offer["measure"], self.reading)
                ):
                    raise ValueError("expired observation")
                return self.reading.copy()
        except Exception:
            with self._lock:
                self._clear()
            raise
