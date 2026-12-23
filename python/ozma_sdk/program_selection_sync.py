"""Authenticated synchronization of coordinate-only program selections."""

from .program_https import https_exchange, make_post_handler
import json
import hashlib
from .program_selection import SelectionStore
from .widget_models import validate_model


def digest(model):
    return hashlib.sha256(
        json.dumps(
            validate_model(model), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


class SelectionSyncService:
    """Host endpoint. The resolver supplies trusted records and the current model."""

    def __init__(self, store, resolve_context):
        if not callable(resolve_context):
            raise TypeError("trusted context resolver is required")
        self.store = store
        self.resolve_context = resolve_context

    def handle(self, session, request):
        if type(request) is not dict or set(request) != {
            "operation",
            "appId",
            "revision",
            "key",
            "modelRevision",
            "digest",
            "selection",
        }:
            raise ValueError("invalid selection request")
        if (
            request["operation"] not in ("load", "save")
            or type(request["appId"]) is not str
            or type(request["revision"]) is not str
            or type(request["key"]) is not str
            or type(request["modelRevision"]) is not int
        ):
            raise ValueError("invalid selection request")
        context = self.resolve_context(
            session, request["appId"], request["revision"], request["key"]
        )
        if not isinstance(context, dict) or set(context) != {"records", "model"}:
            raise ValueError("invalid trusted selection context")
        records, model = context["records"], context["model"]
        app = records["application"]
        if (
            request["digest"] != digest(model)
            or str(app["revision"]) != request["revision"]
            or app["app_id"] != request["appId"]
            or model.get("revision") != request["modelRevision"]
        ):
            raise ValueError("stale settings version")
        if request["operation"] == "save":
            self.store.save(
                session, records, request["key"], model, request["selection"]
            )
        elif request["selection"] is not None:
            raise ValueError("invalid selection request")
        value = self.store.load(session, records, request["key"], model)
        return {"selection": value}


class RemoteSelectionStore:
    """SelectionStore-compatible client; only identity, revisions and coordinates cross TLS."""

    def __init__(self, exchange):
        if not callable(exchange):
            raise TypeError("exchange callable required")
        self.exchange = exchange

    @classmethod
    def https(cls, url, token, *, cafile=None, timeout=10):
        return cls(
            https_exchange(url, token, cafile=cafile, timeout=timeout, selection=True)
        )

    def _request(self, operation, records, key, model, selection=None):
        app = records["application"]
        if operation == "save":
            SelectionStore._selection(validate_model(model), selection)
        response = self.exchange(
            {
                "operation": operation,
                "appId": app["app_id"],
                "revision": str(app["revision"]),
                "key": key,
                "digest": digest(model),
                "modelRevision": model["revision"],
                "selection": selection,
            }
        )
        if type(response) is not dict or set(response) != {"selection"}:
            raise ValueError("invalid selection response")
        if response["selection"] is not None:
            SelectionStore._selection(validate_model(model), response["selection"])
        return response["selection"]

    def save(self, session, records, key, model, selection):
        self._request("save", records, key, model, selection)

    def load(self, session, records, key, model):
        return self._request("load", records, key, model)


def make_selection_post_handler(service, resolve_session):
    """Build the authenticated HTTPS host handler for POST /selection."""
    return make_post_handler(service, resolve_session, path="/selection")
