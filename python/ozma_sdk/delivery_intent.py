"""Bounded delivery tasks. No executable adapters or grants in packages."""

import hashlib
import json
from pathlib import Path

DOCUMENTS = frozenset(("writer", "sheets", "slides", "canvas", "draw"))
COMMANDS = json.loads(
    (Path(__file__).parent / "contracts/document-commands.json").read_text()
)


def document_commands(kind):
    excluded = set() if kind == "writer" else set(COMMANDS["richTextOnly"])
    return [
        dict(
            id=g["id"],
            label=g["label"],
            commands=[
                dict(
                    id=k,
                    label=COMMANDS["labels"][k],
                    confirmation=k in COMMANDS["confirmation"],
                )
                for k in g["members"]
                if k not in excluded
            ],
        )
        for g in COMMANDS["groups"]
    ]


def bind_commands(application, intent, groups):
    labels = {}
    for group in groups:
        labels[group["id"]] = group["label"]
        members = []
        for command in group["commands"]:
            key = command["id"]
            members.append(key)
            labels[key] = command["label"]
            if key == "commit":
                continue  # The existing service-owned save task.
            task = "document." + key
            application["tasks"][task] = {
                "contract": "org.ozma.document",
                "revision": "1",
                "operation": key,
                "permissions": [],
                "confirmation": command["confirmation"],
            }
            intent["tasks"].append(
                {
                    "id": task,
                    "application_task": task,
                    "phase": "editing",
                    "mode": "edit",
                    "role": "primary" if group["id"] == "primary" else "supporting",
                }
            )
            intent["controls"].append(
                {
                    "id": key,
                    "target": task,
                    "activation": "discrete",
                    "cadence": "one-shot",
                    "feedback": {"source": "local", "kind": "preview"},
                }
            )
        intent["groups"].append(
            {"id": group["id"], "members": members, "relations": ["affinity"]}
        )
    intent["extensions"] = {"org.ozma.command-bar/1": {"labels": labels}}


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


WORKSPACE = "org.ozma.document-workspace/1"


def records(app, *, legacy=False, workspace=True):
    role, name = app["kind"], app["id"]
    if role not in ROLES:
        raise ValueError("unsupported presentation")
    base = {k: v for k, v in app.items() if k not in ("application", "intent")}
    groups = document_commands(role) if role in DOCUMENTS and not legacy else []
    if groups:
        base = {"manifest": base, "commands": groups}
        if workspace:
            base["workspace"] = WORKSPACE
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
    if groups:
        bind_commands(application, intent, groups)
        if workspace:
            application["state"]["selection"] = {
                "owner": "local",
                "value": {"type": ["string", "null"]},
            }
            application["tasks"]["document.select"] = {
                "contract": "org.ozma.document",
                "revision": "1",
                "operation": "select",
                "permissions": [],
                "confirmation": False,
                "updates": "selection",
            }
            intent["tasks"].append(
                {
                    "id": "document.select",
                    "application_task": "document.select",
                    "phase": "editing",
                    "mode": "edit",
                    "role": "primary",
                }
            )
            intent["controls"].append(
                {
                    "id": "switch-document",
                    "target": "document.select",
                    "arguments": [{"name": "id", "type": "string"}],
                    "activation": "discrete",
                    "cadence": "one-shot",
                    "feedback": {"source": "local", "kind": "preview"},
                }
            )
            intent["extensions"][WORKSPACE] = {
                "picker": "switch-document",
                "label": "Switch document",
                "save": "commit",
            }
    return {"application": application, "intent": intent}


def verify(app):
    if not isinstance(app.get("intent"), dict):
        raise ValueError("invalid intent")
    extensions = app["intent"].get("extensions", {})
    if not isinstance(extensions, dict):
        raise ValueError("invalid extensions")
    expected = records(
        app, legacy=not app["intent"].get("groups"), workspace=WORKSPACE in extensions
    )
    for key, record in expected.items():
        if json.dumps(app.get(key), sort_keys=True) != json.dumps(
            record, sort_keys=True
        ):
            raise ValueError(f"missing or unsupported {key} binding for {app['id']}")
    return app["intent"]["content"][0]["role"], app["application"]["tasks"]["inspect"][
        "operation"
    ]


def resolve_commands(app):
    """Resolve the admitted package to controls for any command-bar adapter."""
    verify(app)
    intent = app["intent"]
    if not intent["groups"]:
        return []
    labels = intent["extensions"]["org.ozma.command-bar/1"]["labels"]
    controls = {c["id"]: c["target"] for c in intent["controls"]}
    tasks = app["application"]["tasks"]
    return [
        dict(
            id=g["id"],
            label=labels[g["id"]],
            commands=[
                dict(
                    id=k,
                    label=labels[k],
                    confirmation=tasks[controls[k]]["confirmation"],
                )
                for k in g["members"]
            ],
        )
        for g in intent["groups"]
    ]
