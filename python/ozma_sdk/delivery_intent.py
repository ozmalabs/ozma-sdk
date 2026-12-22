"""Bounded delivery tasks. No executable adapters or grants in packages."""

import hashlib
import json

ROLES = {
    "writer": "rich-text",
    "sheets": "spreadsheet",
    "slides": "presentation",
    "canvas": "vector-canvas",
    "draw": "semantic-diagram",
    "notes": "plain-text",
    "markdown": "markdown-text",
    "contacts": "address-book",
    "calendar": "dated-events",
    "admin": "operations-overview",
}


def records(app):
    role, name = app["kind"], app["id"]
    if role not in ROLES:
        raise ValueError("unsupported presentation")
    base = {k: v for k, v in app.items() if k not in ("application", "intent")}
    revision = hashlib.sha256(
        json.dumps(
            base, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()
    operation = "overview" if role == "admin" else "state.read"
    application = {
        "schema": "org.ozma.application/1",
        "app_id": name,
        "revision": revision,
        "state": {
            "content": {
                "owner": "service",
                "value": {"type": "object" if role == "admin" else "string"},
            }
        },
        "tasks": {
            "inspect": {
                "contract": "org.ozma.delivery",
                "revision": "1",
                "operation": operation,
                "permissions": [role],
                "confirmation": False,
            }
        },
    }
    intent = {
        "schema": "org.ozma.interface-intent/1",
        "profile_revision": "draft-1",
        "document_id": "delivery-inspect",
        "revision": revision,
        "application": {"id": name, "revision": revision},
        "predicate_vocabulary": "org.ozma.interface-predicate/1",
        "content": [
            {
                "id": "content",
                "entity": {"type": "application", "scope": "delivery", "id": name},
                "role": ROLES[role],
                "visibility": ["visible"],
                "attention": {"audience": "principal", "urgency": "primary"},
            }
        ],
        "controls": [
            {
                "id": "open",
                "target": "inspect",
                "activation": "discrete",
                "cadence": "one-shot",
                "feedback": {"source": "service", "kind": "confirmed"},
            }
        ],
        "tasks": [
            {
                "id": "inspect",
                "application_task": "inspect",
                "phase": "view",
                "mode": "read",
                "role": "primary",
            }
        ],
        "groups": [],
        "rules": [],
    }
    if operation == "state.read":
        application["tasks"]["save"] = {
            "contract": "org.ozma.delivery",
            "revision": "1",
            "operation": "state.put",
            "permissions": [role],
            "confirmation": False,
            "updates": "content",
        }
        intent["tasks"].append(
            {
                "id": "save",
                "application_task": "save",
                "phase": "editing",
                "mode": "edit",
                "role": "primary",
                "completion_events": ["owner-committed"],
            }
        )
        intent["controls"].append(
            {
                "id": "commit",
                "target": "save",
                "activation": "discrete",
                "cadence": "one-shot",
                "arguments": [
                    {"name": "version", "type": "integer"},
                    {"name": "value", "type": "string"},
                ],
                "feedback": {"source": "service", "kind": "confirmed"},
            }
        )
    return {"application": application, "intent": intent}


def verify(app):
    expected = records(app)
    for key, record in expected.items():
        if json.dumps(app.get(key), sort_keys=True) != json.dumps(
            record, sort_keys=True
        ):
            raise ValueError(f"missing or unsupported {key} binding for {app['id']}")
    return app["intent"]["content"][0]["role"], app["application"]["tasks"]["inspect"][
        "operation"
    ]
