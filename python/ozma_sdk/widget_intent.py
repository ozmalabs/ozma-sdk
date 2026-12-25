"""Compile a bounded widget inventory into reviewable Ozma records."""

import hashlib
import json
import re

PROFILE = "org.ozma.widget-import/1"
DISPLAY_ROLES = (
    "text-area",
    "range",
    "progress",
    "list",
    "tree",
    "table",
    "menu",
    "choice",
)
ACTIVATION = {"button": "discrete", "text-input": "absolute", "toggle": "latching"}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value
    ):
        raise ValueError("invalid widget or task identifier")
    return value


def compile_tree(
    app_id,
    nodes,
    bindings=None,
    *,
    command_rules=None,
    resources=None,
    model_contracts=None,
    transitions=None,
    timeline=None,
    scene=None,
    keyframes=None,
):
    """Bindings map widget IDs to explicit Application IR task declarations."""
    identifier(app_id)
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 256:
        raise ValueError("invalid widget count")
    if bindings is None:
        bindings = {}
    if not isinstance(bindings, dict):
        raise ValueError("invalid bindings")
    tasks = {
        "inspect": dict(
            contract="org.ozma.widget-import",
            revision="1",
            operation="inspect",
            permissions=[],
            confirmation=False,
        )
    }
    content = []
    controls = []
    issues = []
    ancestors = {}
    active = {}
    states = {}
    containers = set()
    for i, node in enumerate(nodes):
        if set(node) != {"id", "parent", "role", "label", "visible", "enabled"}:
            raise ValueError("unexpected widget fields")
        key = identifier(node["id"])
        parent = node["parent"]
        role = node["role"]
        if (
            key in ancestors
            or (i == 0 and parent is not None)
            or (i and parent not in containers)
            or (i and role == "window")
        ):
            raise ValueError("duplicate or unparented widget")
        ancestors[key] = 1 if parent is None else ancestors[parent] + 1
        if role in ("window", "group"):
            containers.add(key)
        if ancestors[key] > 32 or role not in (
            *ACTIVATION,
            *DISPLAY_ROLES,
            "window",
            "group",
            "label",
            "unsupported",
        ):
            raise ValueError("unsupported tree")
        if (
            type(node["visible"]) is not bool
            or type(node["enabled"]) is not bool
            or not isinstance(node["label"], str)
            or len(node["label"]) > 1024
        ):
            raise ValueError("invalid widget metadata")
        visible = node["visible"] and (parent is None or states[parent])
        states[key] = visible
        active[key] = (
            visible
            and node["enabled"]
            and role != "unsupported"
            and (parent is None or active[parent])
        )
        content.append(
            dict(
                id=key,
                entity=dict(type="widget", scope=app_id, id=key),
                role=role,
                relationships=[parent] if parent else [],
                visibility=["visible"] if visible else ["silence"],
                attention=dict(audience="principal", urgency="supporting"),
            )
        )
        if role == "unsupported":
            issues.append(dict(id=key, reason="unsupported"))
        if role in DISPLAY_ROLES:
            issues.append(dict(id=key, reason="structure-only"))
        if key not in bindings:
            if role in ACTIVATION:
                issues.append(dict(id=key, reason="unbound"))
            continue
        spec = bindings[key]
        if (
            role not in ACTIVATION
            or not isinstance(spec, dict)
            or set(spec)
            != {"contract", "revision", "operation", "permissions", "confirmation"}
        ):
            raise ValueError("invalid task declaration")
        for k in ("contract", "revision", "operation"):
            identifier(spec[k])
        perms = spec["permissions"]
        if (
            type(spec["confirmation"]) is not bool
            or not isinstance(perms, list)
            or len(perms) > 32
            or len({identifier(p) for p in perms}) != len(perms)
        ):
            raise ValueError("invalid task policy")
        if not active[key]:
            # Inactive controls carry no task or permissions. Keep this
            # representation reconstructible from the admitted records alone.
            issues.append(dict(id=key, reason="unbound"))
            continue
        target = "invoke." + key
        tasks[target] = spec
        arguments = (
            []
            if role == "button"
            else [dict(name="value", type="boolean" if role == "toggle" else "string")]
        )
        controls.append(
            dict(
                id=key,
                target=target,
                activation=ACTIVATION[role],
                arguments=arguments,
                cadence="one-shot",
                feedback=dict(source="service", kind="confirmed"),
            )
        )
    if bindings.keys() - ancestors.keys():
        raise ValueError("unknown binding")
    application = dict(
        schema="org.ozma.application/1", app_id=app_id, state={}, tasks=tasks
    )
    intent = dict(
        schema="org.ozma.interface-intent/1",
        profile_revision="draft-1",
        document_id=app_id,
        predicate_vocabulary="org.ozma.interface-predicate/1",
        content=content,
        controls=controls,
        tasks=[
            dict(
                id=k,
                application_task=k,
                phase="view" if k == "inspect" else "editing",
                mode="read" if k == "inspect" else "edit",
                role="primary",
            )
            for k in tasks
        ],
        groups=[],
        rules=[],
        extensions={PROFILE: dict(nodes=nodes, diagnostics=issues)},
    )
    if scene is not None:
        from .scene import Sequence, validate_scene

        checked = validate_scene(scene)
        segments = [] if keyframes is None else Sequence(checked, keyframes).segments()
        intent["extensions"]["org.ozma.scene/1"] = dict(
            scene=checked, keyframes=keyframes, segments=segments
        )
    elif keyframes is not None:
        raise ValueError("scene required for keyframes")
    if timeline is not None:
        from .temporal import validate_timeline

        targets = {n["id"] for n in nodes if n["role"] == "label" and states[n["id"]]}
        intent["extensions"]["org.ozma.temporal/1"] = validate_timeline(
            timeline, targets
        )
    if resources is not None:
        from .program_contract import dependencies

        application["resources"] = dependencies(intent, resources)
        if command_rules is None:
            command_rules = {}
    if model_contracts is not None:
        from .program_contract import bind_models

        bind_models(application, intent, model_contracts, active)
    if transitions is not None:
        from .program_transition import compile_transitions

        application["transitions"] = compile_transitions(intent, transitions)
        if command_rules is None:
            command_rules = {}
    if command_rules is not None:
        from .program_intent import PROFILE as commands, compile_commands

        intent["extensions"][commands] = compile_commands(
            intent,
            command_rules,
            application.get("resources"),
            application.get("transitions"),
        )
    raw = json.dumps([application, intent], sort_keys=True, separators=(",", ":"))
    revision = hashlib.sha256(raw.encode()).hexdigest()
    application["revision"] = intent["revision"] = revision
    intent["application"] = dict(id=app_id, revision=revision)
    return json.loads(json.dumps(dict(application=application, intent=intent)))


def validate_records(records):
    """Rebuild every record; integrity alone does not authorize execution."""
    try:
        application = records["application"]
        bindings = {
            k[7:]: v for k, v in application["tasks"].items() if k.startswith("invoke.")
        }
        nodes = records["intent"]["extensions"][PROFILE]["nodes"]
        from .program_intent import PROFILE as commands

        profile = records["intent"]["extensions"].get(commands)
        from .program_contract import MODELS

        expected = compile_tree(
            application["app_id"],
            nodes,
            bindings,
            command_rules=profile["rules"] if profile is not None else None,
            resources=application.get("resources"),
            transitions=application.get("transitions"),
            timeline=records["intent"]["extensions"].get("org.ozma.temporal/1"),
            scene=records["intent"]["extensions"]
            .get("org.ozma.scene/1", {})
            .get("scene"),
            keyframes=records["intent"]["extensions"]
            .get("org.ozma.scene/1", {})
            .get("keyframes"),
            model_contracts=records["intent"]["extensions"].get(MODELS),
        )
        if json.dumps(records, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("widget record mismatch")
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("invalid widget records") from exc
    return expected
