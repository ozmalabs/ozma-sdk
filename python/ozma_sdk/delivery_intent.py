"""Bounded delivery tasks. No executable adapters or grants in packages."""

import hashlib
import json
import re
from pathlib import Path
from .ozmads_quantity import observation, timed, valid_decimal, valid_quantity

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
SAVE_INTENT = "org.ozma.document-save/1"
DEFAULT_SAVE = json.loads(
    (Path(__file__).parent / "contracts/document-save.json").read_text()
)


def validate_save(policy):
    def fields(value, keys):
        if not isinstance(value, dict) or set(value) != set(keys):
            raise ValueError("invalid save intent fields")

    fields(policy, DEFAULT_SAVE)
    for key in ("task", "control", "conflict", "completion"):
        if policy[key] != DEFAULT_SAVE[key]:
            raise ValueError("unsupported save obligation")
    for key in ("flushOn", "retryOn"):
        events = policy[key]
        if (
            not isinstance(events, list)
            or any(e not in DEFAULT_SAVE[key] for e in events)
            or len(events) != len(set(events))
        ):
            raise ValueError("unsupported save event")
    if "leave" not in policy["flushOn"] or "explicit" not in policy["retryOn"]:
        raise ValueError("missing safe navigation or retry")
    trigger = policy["trigger"]
    fields(trigger, DEFAULT_SAVE["trigger"])
    if (
        not all(type(n) is int for n in trigger.values())
        or not 100 <= trigger["afterIdleMs"] <= trigger["maxWaitMs"] <= 60000
    ):
        raise ValueError("invalid save timing")
    recovery = policy["recovery"]
    if recovery is not None:
        fields(recovery, DEFAULT_SAVE["recovery"])
        if (
            recovery["storage"] != "device-opt-in"
            or type(recovery["afterIdleMs"]) is not int
            or not 50 <= recovery["afterIdleMs"] <= trigger["afterIdleMs"]
        ):
            raise ValueError("invalid draft recovery")


TEXT_DOCUMENTS = frozenset({"notes", "markdown"})
SURFACES = {ROLES[k]: k for k in DOCUMENTS - {"draw"}}
DOCUMENT_PROFILE = "org.ozma.document/1"
COMPOSITION = "org.ozma.workspace/1"
CELL_VIEW = "org.ozma.workspace-cell/1"
DATA_BYTES = (Path(__file__).parent / "contracts/workspace-data-v1.json").read_bytes()
DATA_CONTRACT = json.loads(DATA_BYTES)
DATA_REVISION = hashlib.sha256(DATA_BYTES).hexdigest()


def _valid_dispatch(policy):
    limits = {"maxConcurrent": 8, "maxPerRun": 16, "receiptCapacity": 1024}
    return (
        isinstance(policy, dict)
        and set(policy)
        == {"schema", "operation", "provider", "evidence", "controls", *limits}
        and policy["schema"] == "org.ozma.maintenance-dispatch/1"
        and policy["operation"] == "record-service-request"
        and policy["provider"] in ("local-ledger", "remote-ledger", "ozagia-console")
        and policy["evidence"] == "accepted"
        and policy["controls"] == ["suspend", "resume", "cancel"]
        and all(
            type(policy[k]) is int and 1 <= policy[k] <= limit
            for k, limit in limits.items()
        )
    )


def compose_workspace(source):
    """Bind an ordered set of selectable document surfaces to one package."""

    if (
        set(source)
        - {
            "bindings",
            "refreshMs",
            "dataContract",
            "countProviders",
            "countPolicy",
            "notifyOnSave",
            "watchReadings",
        }
        != {"schema", "id", "title", "surfaces"}
        or source["schema"] != COMPOSITION
        or not isinstance(source["surfaces"], list)
        or not 2 <= len(source["surfaces"]) <= 12
    ):
        raise ValueError("invalid workspace")
    members = []
    children = []
    for part in source["surfaces"]:
        if (
            not isinstance(part, dict)
            or not isinstance(part.get("id"), str)
            or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", part["id"])
            or "schema" in part
            or any(m["id"] == part["id"] for m in members)
        ):
            raise ValueError("invalid or duplicate surface")
        # Stable across reorder/rename. Resource keys separately bind the parent.
        identity = json.dumps(
            [source["id"], part["id"]], separators=(",", ":")
        ).encode()
        target = "surface-" + hashlib.sha256(identity).hexdigest()
        child = compose({**part, "schema": DOCUMENT_PROFILE, "id": target})
        members.append(
            dict(
                id=part["id"], target=target, revision=child["application"]["revision"]
            )
        )
        children.append(child)
    parent = dict(
        id=source["id"],
        kind="workspace",
        title=source["title"],
        files=[],
        widgets=[],
        composition={
            "schema": COMPOSITION,
            "selection": "local-exclusive",
            "members": members,
        },
    )
    if "dataContract" in source:
        if (
            source["dataContract"] != DATA_CONTRACT["schema"]
            or "bindings" not in source
        ):
            raise ValueError("unsupported workspace data contract")
        parent["composition"]["dataContract"] = source["dataContract"]
        parent["composition"]["dataRevision"] = DATA_REVISION
    if "bindings" in source:
        bindings = source["bindings"]
        if not isinstance(bindings, list) or not 1 <= len(bindings) <= 16:
            raise ValueError("invalid binding count")
        roles = {s["id"]: s["role"] for s in source["surfaces"]}
        seen = set()
        for b in bindings:
            if (
                not isinstance(b, dict)
                or not {"id", "label", "source", "targets", "access", "type"}
                <= b.keys()
                or not isinstance(b["id"], str)
                or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", b["id"])
                or b["id"] in seen
                or not isinstance(b["label"], str)
                or not 1 <= len(b["label"]) <= 80
                or not isinstance(b["source"], str)
                or b["source"] not in roles
                or b["access"] != "read"
                or not isinstance(b["targets"], list)
                or not 1 <= len(b["targets"]) < len(roles)
                or any(
                    not isinstance(t, str) or t not in roles or t == b["source"]
                    for t in b["targets"]
                )
                or len(set(b["targets"])) != len(b["targets"])
            ):
                raise ValueError("invalid read-only binding")
            fields = b.keys() - {"id", "label", "source", "targets", "access", "type"}
            incident = b.get("incident")
            if "incident" in b:
                if (
                    not isinstance(incident, dict)
                    or set(incident)
                    not in (
                        {"schema", "trigger", "retention", "acknowledgement"},
                        {
                            "schema",
                            "trigger",
                            "retention",
                            "acknowledgement",
                            "response",
                        },
                    )
                    or incident["schema"] != "org.ozma.incident/1"
                    or incident["trigger"] != "publication"
                    or type(incident["retention"]) is not int
                    or not 1 <= incident["retention"] <= 64
                    or incident["acknowledgement"] != "explicit"
                    or (
                        "response" in incident
                        and (
                            not isinstance(incident["response"], dict)
                            or incident["response"].get("schema")
                            != "org.ozma.incident-response/1"
                            or incident["response"].get("on") != "open"
                            or incident["response"].get("operation")
                            != "request-maintenance"
                            or incident["response"].get("provider") != "local-register"
                            or set(incident["response"])
                            not in (
                                {"schema", "on", "operation", "provider"},
                                {"schema", "on", "operation", "provider", "queue"},
                            )
                            or (
                                "queue" in incident["response"]
                                and (
                                    not isinstance(incident["response"]["queue"], dict)
                                    or set(incident["response"]["queue"]) - {"dispatch"}
                                    != {
                                        "schema",
                                        "capacity",
                                        "leaseMs",
                                        "maxAttempts",
                                        "retryMs",
                                    }
                                    or (
                                        "dispatch" in incident["response"]["queue"]
                                        and not _valid_dispatch(
                                            incident["response"]["queue"]["dispatch"]
                                        )
                                    )
                                    or incident["response"]["queue"].get("schema")
                                    != "org.ozma.maintenance-queue/1"
                                    or any(
                                        type(incident["response"]["queue"].get(key))
                                        is not int
                                        or not low
                                        <= incident["response"]["queue"][key]
                                        <= high
                                        for key, low, high in (
                                            ("capacity", 1, 256),
                                            ("leaseMs", 1000, 300000),
                                            ("maxAttempts", 1, 10),
                                            ("retryMs", 1000, 86400000),
                                        )
                                    )
                                )
                            )
                        )
                    )
                    or b["type"] != "quantity"
                    or not isinstance(b.get("measure"), dict)
                    or b["measure"].get("provenance") != "publisher"
                    or b["measure"].get("statistic") != "sustained-outside"
                ):
                    raise ValueError("invalid incident binding policy")
            role = roles[b["source"]]
            if (
                b["type"] == "quantity"
                and isinstance(b.get("measure"), dict)
                and b["measure"].get("provenance") == "publisher"
            ):
                if (
                    fields - {"incident"}
                    != (
                        {"measure", "input"}
                        if "statistic" in b["measure"]
                        else {"measure"}
                    )
                    or "dataContract" not in source
                    or not valid_quantity(b["measure"])
                    or len(b["targets"]) != 1
                ):
                    raise ValueError("invalid publisher binding")
                seen.add(b["id"])
                continue
            if b["type"] in ("literal-text", "money", "quantity"):
                if b["type"] != "literal-text":
                    if "dataContract" not in source or not valid_measure(
                        b["type"], b.get("measure")
                    ):
                        raise ValueError("invalid decimal measurement contract")
                    fields = fields - {"measure"}
                    if timed(b["measure"]):
                        cols = [
                            b.get(k)
                            for k in ("column", "timestampColumn", "qualityColumn")
                        ]
                        if (
                            any(type(c) is not int or not 1 <= c <= 100 for c in cols)
                            or len(set(cols)) != 3
                        ):
                            raise ValueError("expected distinct observation columns")
                        fields -= {"timestampColumn", "qualityColumn"}
                if (
                    fields != {"document", "row", "column"}
                    or role != "spreadsheet"
                    or b["document"] != "primary"
                    or type(b["row"]) is not int
                    or not 1 <= b["row"] <= 500
                    or type(b["column"]) is not int
                    or not 1 <= b["column"] <= 100
                ):
                    raise ValueError("invalid cell binding")
            else:
                if fields != {"measure"} or not isinstance(b["measure"], str):
                    raise ValueError("invalid measure")
                provider = DATA_CONTRACT["providers"].get(b["measure"])
                if (
                    not provider
                    or role not in provider["roles"]
                    or b["type"] != provider["type"]
                    or b["access"] != DATA_CONTRACT["access"]
                    or (
                        "dataContract" not in source
                        and b["measure"] not in ("document-count", "slide-count")
                    )
                ):
                    raise ValueError("unsupported collection measure")
            seen.add(b["id"])
        by_id = {b["id"]: b for b in bindings}
        for b in bindings:
            if "input" not in b:
                continue
            raw = by_id.get(b["input"]) if isinstance(b["input"], str) else None
            expected = {
                k: v
                for k, v in b["measure"].items()
                if k not in ("statistic", "window", "range")
            }
            if (
                not raw
                or raw["type"] != "quantity"
                or raw["source"] != b["source"]
                or raw["targets"] != b["targets"]
                or raw["measure"] != expected
            ):
                raise ValueError(
                    "aggregate requires a matching local publisher binding"
                )
        # Pin incident policy in the package. Offers expose the measure only.
        parent["composition"]["bindings"] = bindings
    if "countPolicy" in source:
        policy = source["countPolicy"]
        if (
            "dataContract" not in source
            or "countProviders" in source
            or not isinstance(policy, dict)
            or set(policy) != {"providers", "freshness", "maxCollectionBytes"}
            or policy["freshness"] != "current"
            or type(policy["maxCollectionBytes"]) is not int
            or not 0 <= policy["maxCollectionBytes"] <= 1048576
            or not isinstance(policy["providers"], list)
            or not 1 <= len(policy["providers"]) <= 3
            or any(
                p not in ("worker", "summary", "collection")
                for p in policy["providers"]
            )
            or len(set(policy["providers"])) != len(policy["providers"])
            or not any(b["type"] == "integer" for b in bindings)
        ):
            raise ValueError("unsupported count policy")
        parent["composition"]["countPolicy"] = policy
    if "notifyOnSave" in source:
        if source["notifyOnSave"] != "same-origin" or "refreshMs" not in source:
            raise ValueError("unsupported save notification")
        parent["composition"]["notifyOnSave"] = "same-origin"
    if "watchReadings" in source:
        if source["watchReadings"] != "prefer-owner" or "refreshMs" not in source:
            raise ValueError("unsupported reading subscription")
        parent["composition"]["watchReadings"] = "prefer-owner"
    if "countProviders" in source:
        if (
            "dataContract" not in source
            or source["countProviders"] != ["summary", "collection"]
            or not any(b["type"] == "integer" for b in bindings)
        ):
            raise ValueError("unsupported count provider order")
        parent["composition"]["countProviders"] = source["countProviders"]
    if "refreshMs" in source:
        interval = source["refreshMs"]
        if (
            "bindings" not in source
            or type(interval) is not int
            or not 5000 <= interval <= 300000
        ):
            raise ValueError("invalid reading refresh interval")
        parent["composition"]["refreshMs"] = interval
    parent.update(workspace_records(parent))
    return parent, children


def workspace_records(parent):
    base = {k: v for k, v in parent.items() if k not in ("application", "intent")}
    revision = hashlib.sha256(
        json.dumps(base, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    application = {
        "schema": "org.ozma.application/1",
        "app_id": parent["id"],
        "revision": revision,
        "state": {"selection": {"owner": "local", "value": {"type": "string"}}},
        "tasks": {
            "select": {
                "contract": "org.ozma.workspace",
                "revision": "1",
                "operation": "select",
                "permissions": ["workspace"],
                "confirmation": False,
                "updates": "selection",
            }
        },
    }
    intent = {
        "schema": "org.ozma.interface-intent/1",
        "profile_revision": "draft-1",
        "document_id": "workspace",
        "revision": revision,
        "application": {"id": parent["id"], "revision": revision},
        "predicate_vocabulary": "org.ozma.interface-predicate/1",
        "content": [
            {
                "id": "workspace",
                "entity": {
                    "type": "application",
                    "scope": "delivery",
                    "id": parent["id"],
                },
                "role": "document-workspace",
                "visibility": ["visible"],
                "attention": {"audience": "principal", "urgency": "primary"},
            }
        ],
        "controls": [
            {
                "id": "switch-surface",
                "target": "select",
                "activation": "discrete",
                "cadence": "one-shot",
                "arguments": [{"name": "id", "type": "string"}],
                "feedback": {"source": "local", "kind": "preview"},
            }
        ],
        "tasks": [
            {
                "id": "select",
                "application_task": "select",
                "phase": "view",
                "mode": "read",
                "role": "primary",
            }
        ],
        "groups": [],
        "rules": [],
        "extensions": {
            COMPOSITION: {"selection": "local-exclusive", "control": "switch-surface"}
        },
    }
    if "bindings" in parent["composition"]:
        intent["extensions"][CELL_VIEW] = {
            "when": "open",
            "access": "read",
            "storage": "transient",
            "missing": "unavailable",
        }
    if "refreshMs" in parent["composition"]:
        intent["extensions"][CELL_VIEW].update(
            when="visible",
            intervalMs=parent["composition"]["refreshMs"],
            onFailure="clear",
        )
    if "notifyOnSave" in parent["composition"]:
        intent["extensions"][CELL_VIEW]["notifyOnSave"] = "same-origin"
    if "watchReadings" in parent["composition"]:
        intent["extensions"][CELL_VIEW]["watchReadings"] = "prefer-owner"
    return dict(application=application, intent=intent)


def valid_budget(m):
    return (
        isinstance(m, dict)
        and set(m) == {"schema", "currency", "scale", "period", "scope", "freshness"}
        and m["schema"] == "org.ozma.approved-budget/1"
        and m["freshness"] == "current"
        and type(m["scale"]) is int
        and 0 <= m["scale"] <= 4
        and all(
            isinstance(m[k], str) and re.fullmatch(pattern, m[k])
            for k, pattern in (
                ("currency", "[A-Z]{3}"),
                ("period", "[1-9][0-9]{3}-Q[1-4]"),
                ("scope", "[A-Za-z0-9][A-Za-z0-9_.-]{0,95}"),
            )
        )
    )


def valid_measure(kind, measure):
    return (
        valid_quantity(measure)
        if kind == "quantity"
        else kind == "money" and valid_budget(measure)
    )


def valid_amount(value, measure):
    scale = measure["scale"]
    return valid_decimal(
        value,
        precision=measure.get("precision", 18 + scale),
        scale=scale,
        signed=measure.get("signed", False),
    )


def cell_observation(collection, binding):
    def cell(key):
        return cell_snapshot(collection, dict(binding, column=binding[key]))

    stamp = cell("timestampColumn")
    if not stamp or not re.fullmatch(r"[1-9][0-9]{0,14}", stamp):
        return None
    return observation(binding["measure"], int(stamp), cell("qualityColumn"))


def workspace_snapshot(collection, binding, version):
    """Measure committed documents only, excluding unsaved editor defaults."""
    if binding["type"] == "literal-text":
        return cell_snapshot(collection, binding)
    if binding["type"] in ("money", "quantity"):
        if timed(binding["measure"]) and not cell_observation(collection, binding):
            return None
        value = cell_snapshot(collection, binding)
        return value if valid_amount(value, binding["measure"]) else None
    if version == 0:
        return 0
    files = collection.get("files") if isinstance(collection, dict) else None
    if not isinstance(files, list):
        return None
    provider = DATA_CONTRACT["providers"][binding["measure"]]
    if provider["operation"] == "count-documents":
        return len(files)
    if provider["operation"] != "count-objects":
        raise ValueError("unsupported provider operation")
    total = 0
    for doc in files:
        data = doc.get("data") if isinstance(doc, dict) else None
        if data is None:
            continue
        objects = data.get(provider["field"]) if isinstance(data, dict) else None
        if not isinstance(objects, list):
            return None
        if any(not isinstance(item, dict) for item in objects):
            return None
        total += len(objects)
    return total


def cell_snapshot(collection, binding):
    """Project a bounded literal without evaluating formulas or falling back to array position."""
    try:
        docs = collection["files"]
        matches = [d for d in docs if d.get("slot") == binding["document"]]
        if len(matches) != 1:
            return None
        cells = matches[0]["data"]["cells"]
        if not isinstance(cells, list):
            return None
        row = cells[binding["row"] - 1]
        if not isinstance(row, list):
            return None
        value = row[binding["column"] - 1]
        if (
            isinstance(value, str)
            and value
            and not value.lstrip().startswith("=")
            and len(value.encode()) <= 512
        ):
            return value
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
    ):
        pass
    return None


def compose(source):
    """Compile one declarative document surface without binding an application name."""
    required = {"schema", "id", "title", "role"}
    if (
        not required <= source.keys()
        or source.keys() - required - {"save"}
        or source["schema"] != DOCUMENT_PROFILE
        or not isinstance(source["role"], str)
        or source["role"] not in SURFACES
    ):
        raise ValueError("unsupported document composition")
    policy = source.get("save", DEFAULT_SAVE)
    validate_save(policy)
    base = dict(
        id=source["id"],
        title=source["title"],
        kind="document",
        surface=source["role"],
        files=[],
        widgets=[],
    )
    return {**base, **records(base, save_intent=policy)}


OPERATIONS = "org.ozma.document-operations/1"
SURFACE_OPERATIONS = {
    "sheets": [
        ("sum", "AutoSum", "aggregate", "empty-cell", "sum-contiguous-above-or-left"),
        ("row", "+ Row", "insert", "grid", "append-row"),
        ("column", "+ Column", "insert", "grid", "append-column"),
        ("csv-import", "Import CSV", "file", "local-file", "replace-grid-from-csv"),
        ("csv-export", "Export CSV", "file", "grid", "download-csv"),
    ],
    "slides": [
        ("slide", "＋ Add slide", "insert", "current-slide", "insert-slide-after"),
        ("present", "Present", "present", "current-slide", "toggle-presentation"),
    ],
    "canvas": [
        ("rect", "Rectangle", "insert", "canvas", "add-rectangle"),
        ("ellipse", "Ellipse", "insert", "canvas", "add-ellipse"),
        ("text", "Text", "insert", "canvas", "add-text"),
        ("svg", "Export SVG", "file", "canvas", "download-svg"),
    ],
}


EXTENDED_OPERATIONS = {
    "writer": [
        ("underline", "Underline", "font", "text-selection", "underline-selection"),
        ("strike", "Strikethrough", "font", "text-selection", "strike-selection"),
        (
            "numbered",
            "Numbered list",
            "paragraph",
            "paragraph-selection",
            "numbered-list",
        ),
        ("clear", "Clear formatting", "font", "text-selection", "clear-formatting"),
        ("comment", "Add comment", "review", "text-selection", "comment-selection"),
        ("review", "Review comments", "review", "document", "review-comments"),
        ("checkpoint", "Name version", "versions", "document", "name-version"),
        ("versions", "Version history", "versions", "document", "version-history"),
        ("resolve", "Resolve", "context", "comment", "resolve-comment"),
        ("restore", "Restore", "context", "named-version", "restore-version"),
    ],
    "sheets": [
        (key, label, "aggregate", "empty-cell", key + "-contiguous")
        for key, label in [
            ("average", "Average"),
            ("minimum", "Minimum"),
            ("maximum", "Maximum"),
            ("count", "Count"),
        ]
    ],
    "slides": [
        (key, label, "organize", "current-slide", operation)
        for key, label, operation in [
            ("duplicate", "Duplicate slide", "duplicate-slide"),
            ("earlier", "Move earlier", "move-slide-earlier"),
            ("later", "Move later", "move-slide-later"),
            ("remove", "Delete slide", "delete-slide"),
        ]
    ],
    "canvas": [
        (key, label, "arrange", "selected-shape", operation)
        for key, label, operation in [
            ("duplicate", "Duplicate shape", "duplicate-shape"),
            ("front", "Bring to front", "bring-to-front"),
            ("back", "Send to back", "send-to-back"),
        ]
    ],
}


SELECTION_OPERATIONS = {
    "writer": [
        (key, label, "paragraph", "paragraph-selection", key)
        for key, label in [
            ("align-left", "Align left"),
            ("align-center", "Center"),
            ("align-right", "Align right"),
            ("indent-paragraph", "Indent"),
            ("outdent-paragraph", "Outdent"),
        ]
    ]
    + [
        ("font-family", "Font family", "font", "text-selection", "font-family"),
        ("font-size", "Font size", "font", "text-selection", "font-size"),
        ("reply", "Reply", "context", "comment", "reply"),
        ("compare", "Compare", "context", "named-version", "compare"),
    ],
    "sheets": [
        (key, label, "structure", "cell-range", key)
        for key, label in [
            ("insert-row", "Insert row above"),
            ("insert-column", "Insert column left"),
            ("delete-row", "Delete rows"),
            ("delete-column", "Delete columns"),
            ("sum-range", "Sum selected range"),
        ]
    ],
}


def document_operations(
    adapter, groups, extended=True, selection=True, tracked=True, modern=True
):
    """Semantic command families, independent of the host's layout preference."""
    families = {
        "bold": "font",
        "italic": "font",
        "heading": "paragraph",
        "list": "paragraph",
        "undo": "history",
        "redo": "history",
        "commit": "persistence",
    }
    entries = list(SURFACE_OPERATIONS.get(adapter, ()))
    if extended:
        entries.extend(EXTENDED_OPERATIONS.get(adapter, ()))
    modern = (
        modern
        and tracked
        and extended
        and selection
        and adapter in ("writer", "sheets", "canvas")
    )
    if modern and adapter == "canvas":
        entries.extend(
            (op, label, "arrange", "shape-set", op)
            for op, label in [
                ("align-top", "Align top edges"),
                ("align-right-edges", "Align right edges"),
                ("align-bottom", "Align bottom edges"),
                ("distribute-horizontal", "Distribute horizontally"),
            ]
        )
    elif modern:
        fmt = "DOCX" if adapter == "writer" else "XLSX"
        entries.append(
            (
                "export-office",
                "Export literal " + fmt,
                "file",
                "document",
                "export-office",
            )
        )
    tracked = tracked and extended and selection and adapter in ("writer", "canvas")
    if tracked and adapter == "canvas":
        entries.append(
            ("align-shapes", "Align left edges", "arrange", "shape-set", "align-shapes")
        )
    elif tracked:
        entries.extend(
            [
                (
                    "suggest",
                    "Suggest replacement",
                    "review",
                    "text-selection",
                    "suggest",
                ),
                ("suggestions", "Suggestions", "review", "document", "suggestions"),
                ("accept", "Accept", "context", "suggestion", "accept"),
                ("reject", "Reject", "context", "suggestion", "reject"),
            ]
        )
    return {
        **(
            {"edition": 5 if modern else 4 if tracked else 3 if selection else 2}
            if extended
            else {}
        ),
        "families": {
            c["id"]: families.get(c["id"], "file")
            for g in groups
            for c in g["commands"]
        },
        "operations": [
            dict(id=k, label=label, family=family, subject=subject, operation=op)
            for k, label, family, subject, op in entries
            + (SELECTION_OPERATIONS.get(adapter, []) if selection and extended else [])
        ],
    }


def bind_operations(application, intent, profile):
    intent["extensions"][OPERATIONS] = profile
    for op in profile["operations"]:
        target = "surface." + op["id"]
        application["tasks"][target] = dict(
            contract="org.ozma.document-surface",
            revision="1",
            operation=op["operation"],
            permissions=[],
            confirmation=op["operation"]
            in (
                "delete-slide",
                "restore-version",
                "delete-row",
                "delete-column",
                "accept",
                "reject",
            ),
        )
        intent["tasks"].append(
            dict(
                id=target,
                application_task=target,
                phase="editing",
                mode="edit",
                role="supporting",
            )
        )
        intent["controls"].append(
            dict(
                id=op["id"],
                target=target,
                **(
                    {"arguments": [{"name": "ids", "type": "string-list"}]}
                    if op["subject"] == "shape-set"
                    else {"arguments": [{"name": "id", "type": "integer"}]}
                    if op["family"] == "context"
                    else {
                        "arguments": [
                            {"name": name, "type": "integer"}
                            for name in ("row", "column", "endRow", "endColumn")
                        ]
                    }
                    if op["subject"] == "cell-range"
                    else {
                        "arguments": [
                            {"name": "start", "type": "integer"},
                            {"name": "end", "type": "integer"},
                        ]
                        + (
                            [{"name": "value", "type": "string"}]
                            if op["operation"]
                            in ("font-family", "font-size", "suggest")
                            else []
                        )
                    }
                    if profile.get("edition") in (4, 5)
                    and op["operation"]
                    in (
                        "font-family",
                        "font-size",
                        "suggest",
                        "align-left",
                        "align-center",
                        "align-right",
                        "indent-paragraph",
                        "outdent-paragraph",
                    )
                    else {}
                ),
                activation="discrete",
                cadence="one-shot",
                feedback=dict(source="local", kind="preview"),
            )
        )


def records(
    app, *, legacy=False, workspace=True, save_intent=DEFAULT_SAVE, operations=True
):
    role, name = app["kind"], app["id"]
    if role == "document":
        surface = app.get("surface")
        if (
            not isinstance(surface, str)
            or surface not in SURFACES
            or legacy
            or not workspace
            or save_intent is None
            or app.get("files") != []
            or app.get("widgets") != []
            or app.keys()
            - {
                "id",
                "title",
                "kind",
                "surface",
                "files",
                "widgets",
                "application",
                "intent",
            }
        ):
            raise ValueError("invalid document surface")
        adapter = SURFACES[surface]
    elif role in ROLES:
        surface = ROLES[role]
        adapter = role
    else:
        raise ValueError("unsupported presentation")
    base = {k: v for k, v in app.items() if k not in ("application", "intent")}
    groups = document_commands(adapter) if adapter in DOCUMENTS and not legacy else []
    text_save = role in TEXT_DOCUMENTS and save_intent is not None
    if text_save:
        validate_save(save_intent)
        base = {"manifest": base, "save": save_intent}
    if groups:
        base = {"manifest": base, "commands": groups}
        if operations:
            base["operations"] = document_operations(
                adapter,
                groups,
                operations != "v1",
                operations != "v2",
                operations != "v3",
                operations != "v4",
            )
        if workspace:
            base["workspace"] = WORKSPACE
            if save_intent is not None:
                validate_save(save_intent)
                base["save"] = save_intent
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
                "role": surface,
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
        if operations:
            bind_operations(application, intent, base["operations"])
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
    if text_save or (groups and workspace and save_intent is not None):
        intent.setdefault("extensions", {})
        intent["extensions"][SAVE_INTENT] = json.loads(json.dumps(save_intent))
    return {"application": application, "intent": intent}


def verify(app):
    if app.get("kind") == "workspace":
        expected = workspace_records(app)
        if any(app.get(k) != v for k, v in expected.items()):
            raise ValueError("invalid workspace intent")
        return "document-workspace", "select"
    if not isinstance(app.get("intent"), dict):
        raise ValueError("invalid intent")
    extensions = app["intent"].get("extensions", {})
    if not isinstance(extensions, dict):
        raise ValueError("invalid extensions")
    expected = records(
        app,
        legacy=not app["intent"].get("groups"),
        operations=(
            False
            if OPERATIONS not in extensions
            else "v1"
            if isinstance(extensions[OPERATIONS], dict)
            and "edition" not in extensions[OPERATIONS]
            else "v2"
            if isinstance(extensions[OPERATIONS], dict)
            and extensions[OPERATIONS].get("edition") == 2
            else "v3"
            if isinstance(extensions[OPERATIONS], dict)
            and extensions[OPERATIONS].get("edition") == 3
            else "v4"
            if isinstance(extensions[OPERATIONS], dict)
            and extensions[OPERATIONS].get("edition") == 4
            else True
        ),
        workspace=WORKSPACE in extensions,
        save_intent=extensions.get(SAVE_INTENT),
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
