"""Revision-bound application resources and structured edit policies."""

from copy import deepcopy

from .widget_edit import propose_edit
from .widget_intent import identifier, validate_records

MODELS = "org.ozma.program-models/1"
ROLES = {"table": "cell", "tree": "rename", "text-area": "replace_run"}


def dependencies(intent, resources):
    commands = {c["id"] for c in intent["controls"] if c["activation"] == "discrete"}
    if type(resources) != dict or len(resources) > 256:
        raise ValueError("invalid resources")
    edges = 0
    for key, spec in resources.items():
        identifier(key)
        if type(spec) != dict or set(spec) != {"domain", "producer", "consumers"}:
            raise ValueError("invalid resource contract")
        identifier(spec["domain"])
        owner = identifier(spec["producer"])
        users = spec["consumers"]
        if (
            owner not in commands
            or type(users) != list
            or len(users) > 256
            or any(identifier(k) not in commands for k in users)
            or len(users) != len(set(users))
        ):
            raise ValueError("invalid resource binding")
        edges += len(users)
        if edges > 1024:
            raise ValueError("resource graph too large")
    return deepcopy(resources)


def bind_models(app, intent, contracts, active):
    roles = {n["id"]: n["role"] for n in intent["content"]}
    if type(contracts) != dict or len(contracts) > 256:
        raise ValueError("invalid model contracts")
    for key in sorted(contracts):
        spec = contracts[key]
        role = roles.get(key)
        if (
            not active.get(key)
            or role not in ROLES
            or type(spec) != dict
            or set(spec) - {"fields"}
            != {"permission", "maxLength", "required", "columns"}
        ):
            raise ValueError("invalid model binding")
        columns = spec["columns"]
        if (
            type(columns) != list
            or len(columns) > 128
            or any(type(i) != int or not 0 <= i < 128 for i in columns)
            or len(set(columns)) != len(columns)
            or bool(columns) != (role == "table")
        ):
            raise ValueError("invalid writable columns")
        if (
            type(spec["required"]) != bool
            or type(spec["maxLength"]) != int
            or not 1 <= spec["maxLength"] <= 4096
        ):
            raise ValueError("invalid field constraint")
        target = "model." + key
        if "fields" in spec:
            from .program_fields import validate_field

            fields = spec["fields"]
            if type(fields) != dict or fields.keys() - {str(i) for i in columns}:
                raise ValueError("invalid field columns")
            for i, field in fields.items():
                validate_field(field)
                if field["type"] == "reference" and field["column"] == int(i):
                    raise ValueError("self reference")
        app["tasks"][target] = dict(
            contract=MODELS,
            revision="1",
            operation=ROLES[role],
            permissions=[identifier(spec["permission"])],
            confirmation=False,
        )
        intent["tasks"].append(
            dict(
                id=target,
                application_task=target,
                phase="editing",
                mode="edit",
                role="primary",
            )
        )
    intent["extensions"][MODELS] = deepcopy(contracts)


def edit(records, key, model, proposal, *, revision, authorize):
    """Validate a detached proposal against the owner's admitted revision."""
    data = validate_records(records)
    app = data["application"]
    target = "model." + key
    spec = data["intent"]["extensions"].get(MODELS, {}).get(key)
    if not spec or revision != app["revision"]:
        raise PermissionError("unbound or stale model")
    task = app["tasks"][target]
    proposal = deepcopy(proposal)
    if type(proposal) != dict or proposal.get("op") != task["operation"]:
        raise ValueError("wrong operation")
    if spec["columns"] and proposal.get("column") not in spec["columns"]:
        raise PermissionError("read-only column")
    value = proposal.get("value")
    if task["operation"] == "replace_run":
        if (
            type(value) != dict
            or type(proposal.get("before")) != dict
            or value != {**proposal["before"], "text": value.get("text")}
        ):
            raise ValueError("only text replacement supported")
        value = value.get("text")
    if (
        type(value) != str
        or len(value) > spec["maxLength"]
        or spec["required"]
        and not value.strip()
    ):
        raise ValueError("field constraint")

    def check(req):
        if spec.get("fields"):
            from .program_fields import check_value

            row = list(model["rows"][proposal["row"]])
            row[proposal["column"]] = value
            for col, field in spec["fields"].items():
                if int(col) >= len(row):
                    raise ValueError("missing field")
                if row[int(col)] or spec["required"]:
                    check_value(field, row[int(col)], row=row)
        return (
            authorize(
                dict(
                    appId=app["app_id"],
                    revision=revision,
                    model=key,
                    target=target,
                    task=task,
                    proposal=deepcopy(proposal),
                )
            )
            is True
        )

    return propose_edit(
        model,
        proposal,
        check,
    )
