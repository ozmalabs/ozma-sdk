"""Exact-base OzmaDelta changes for reviewed widget snapshots."""

import json
from .delta_difference import difference, apply_difference
from .widget_intent import validate_records, PROFILE

SCHEMA = "org.ozma.widget-stream/1"


def _index(records):
    if records is None:
        return {}
    value = validate_records(records)
    inventory = value["intent"]["extensions"][PROFILE]
    for obj, key in [
        (inventory, "nodes"),
        (value["intent"], "content"),
        (value["intent"], "controls"),
    ]:
        rows = obj[key]
        obj[key] = {
            "order": [r["id"] for r in rows],
            "items": {r["id"]: r for r in rows},
        }
    return value


def apply(previous, frame):
    if (
        frame.get("schema") != SCHEMA
        or len(frame.get("edits", [])) > 2048
        or len(json.dumps(frame)) > 4_194_304
    ):
        raise ValueError("invalid widget delta")
    if frame["before"] != (previous["application"]["revision"] if previous else None):
        raise ValueError("resnapshot required")
    result = apply_difference(_index(previous), frame["edits"])
    intent = result["intent"]
    for obj, key in [
        (intent["extensions"][PROFILE], "nodes"),
        (intent, "content"),
        (intent, "controls"),
    ]:
        rows = obj[key]
        order = rows["order"]
        items = rows["items"]
        if len(order) > 256 or len(order) != len(items) or set(order) != set(items):
            raise ValueError("invalid widget order")
        obj[key] = [items[k] for k in order]
    if frame["after"] != result["application"]["revision"] or (
        previous
        and previous["application"]["app_id"] != result["application"]["app_id"]
    ):
        raise ValueError("wrong widget revision")
    return validate_records(result)


class Observer:
    def __init__(self, capture, emit):
        self.capture = capture
        self.emit = emit
        self.previous = None

    def tick(self):
        current = validate_records(self.capture())
        old = self.previous
        if old == current:
            return False
        frame = dict(
            schema=SCHEMA,
            before=old["application"]["revision"] if old else None,
            after=current["application"]["revision"],
            edits=difference(_index(old), _index(current)),
        )
        if len(frame["edits"]) > 2048 or len(json.dumps(frame)) > 4_194_304:
            raise ValueError("resnapshot required")
        self.emit(frame)
        self.previous = current
        return True


def authorized_dispatch(
    records, current_revision, authorize, confirm, invoke, *, facts=None
):
    """Build a local event adapter with fresh owner checks on each invocation."""
    records = validate_records(records)
    app = records["application"]
    controls = {c["id"]: c for c in records["intent"]["controls"]}

    def dispatch(widget, value):
        if widget not in controls:
            raise PermissionError("unbound widget")
        control = controls[widget]
        task = app["tasks"][control["target"]]
        args = control["arguments"]
        if (
            (not args and value is not None)
            or (
                args
                and type(value) is not {"string": str, "boolean": bool}[args[0]["type"]]
            )
            or (isinstance(value, str) and len(value) > 65536)
        ):
            raise ValueError("invalid widget input")

        def check():
            from .program_intent import PROFILE as commands, plan

            if (
                commands in records["intent"]["extensions"]
                and control["activation"] == "discrete"
            ):
                groups = plan(records, state=facts() if facts else {})
                if not any(
                    item["id"] == widget and item["enabled"]
                    for group in groups
                    for item in group["items"]
                ):
                    raise PermissionError("command unavailable")
            if (
                current_revision() != app["revision"]
                or authorize(
                    app["app_id"], control["target"], tuple(task["permissions"])
                )
                is not True
            ):
                raise PermissionError("stale or unauthorized control")

        check()
        if task["confirmation"]:
            if confirm(widget, value) is not True:
                raise PermissionError("confirmation required")
            check()
        return invoke(app["revision"], control["target"], value)

    return dispatch
