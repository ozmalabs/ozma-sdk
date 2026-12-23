"""Native, intent-gated writer operations executed by JavaScriptCore."""

import json
from copy import deepcopy
from pathlib import Path

from .delivery_intent import OPERATIONS, verify


WRITER_OPERATIONS = frozenset(
    (
        "font-family",
        "font-size",
        "align-left",
        "align-center",
        "align-right",
        "indent-paragraph",
        "outdent-paragraph",
    )
)
_FONT_OPERATIONS = frozenset(("font-family", "font-size"))
_SELECTION_SUBJECTS = frozenset(("text-selection", "paragraph-selection"))


class WriterOperations:
    """Execute the shared writer_ops.js with detached JSON input and output."""

    asset = "writer_ops.js"
    reducer = "ozmaWriterEdit"

    def __init__(self, app, data, owner, *, authorize, revision=None, confirm=None):
        verify(app)
        if not callable(authorize) or not callable(owner):
            raise TypeError("authorize and owner callbacks are required")
        if revision is None:
            revision = app.get("application", {}).get("revision")
        if revision is None:
            raise ValueError("application revision required")
        self.app = app
        self.data = deepcopy(data)
        self.owner = owner
        self.authorize = authorize
        self.confirm = confirm
        self._busy = False
        self.revision = revision
        import gi

        gi.require_version("JavaScriptCore", "6.0")
        from gi.repository import JavaScriptCore

        self._js = JavaScriptCore
        self._context = JavaScriptCore.Context.new()
        source = (
            Path(__file__)
            .with_name("delivery_assets")
            .joinpath(self.asset)
            .read_text(encoding="utf-8")
        )
        self._context.evaluate(source, -1)
        self._check_exception()
        if self._context.get_value(self.reducer) is None:
            raise ValueError("missing document reducer")

    def _check_exception(self):
        error = self._context.get_exception()
        if error:
            self._context.clear_exception()
            raise ValueError(str(error))

    def dispatch(self, operation, start, end, value=None):
        if self._busy:
            raise RuntimeError("recursive writer operation")
        self._busy = True
        try:
            return self._dispatch(operation, start, end, value)
        finally:
            self._busy = False

    def _dispatch(self, operation, start, end, value):
        if self.app.get("application", {}).get("revision") != self.revision:
            raise ValueError("stale application revision")
        profile = self.app.get("intent", {}).get("extensions", {}).get(OPERATIONS, {})
        record = next(
            (
                item
                for item in profile.get("operations", [])
                if item.get("operation") == operation
            ),
            None,
        )
        if record is None:
            raise ValueError("operation is not authorized by delivery intent")
        verify(self.app)
        event = self._event(record, operation, start, end, value)
        task = self.app["application"]["tasks"]["surface." + record["id"]]
        detached = deepcopy(self.data)
        if self.authorize(deepcopy(event), self.revision) is not True:
            return False
        if task["confirmation"] and (
            not self.confirm or self.confirm(deepcopy(event), self.revision) is not True
        ):
            return False
        data_value = self._js.Value.new_from_json(
            self._context, json.dumps(detached, allow_nan=False)
        )
        event_value = self._js.Value.new_from_json(
            self._context, json.dumps(event, allow_nan=False)
        )
        function = self._context.get_value(self.reducer)
        result = function.function_call([data_value, event_value])
        self._check_exception()
        if result is None:
            raise ValueError("writer operation returned no result")
        output = json.loads(result.to_json(0))
        verify(self.app)
        if (
            self.data != detached
            or self.app["application"]["revision"] != self.revision
        ):
            raise ValueError("stale revision")
        if self.owner(deepcopy(output)) is not True:
            return False
        self.data = deepcopy(output)
        return output

    def _event(self, record, operation, start, end, value):
        if (
            operation not in WRITER_OPERATIONS
            or record["subject"] not in _SELECTION_SUBJECTS
        ):
            raise ValueError("not a writer operation")
        event = {"type": operation, "start": start, "end": end}
        if value is not None:
            event["value"] = value
        return event


class SuggestionOperations(WriterOperations):
    """Bind proposals to a host-resolved principal and authorize each decision."""

    asset = "suggestions.js"
    reducer = "ozmaSuggest"

    def __init__(self, *args, principal_for_session, **kwargs):
        super().__init__(*args, **kwargs)
        self.identity = principal_for_session

    def dispatch(
        self, operation, session, *, start=None, end=None, value=None, subject=None
    ):
        from .widget_archive import _text

        actor = _text(self.identity(session), "authenticated principal")
        return super().dispatch(operation, (start, end), subject, (actor, value))

    def _event(self, record, operation, start, end, value):
        actor, replacement = value
        if operation == "suggest" and record["subject"] == "text-selection":
            return dict(
                type=operation,
                start=start[0],
                end=start[1],
                replacement=replacement,
                author=actor,
            )
        if operation in ("accept", "reject") and record["subject"] == "suggestion":
            return dict(type=operation, id=end, actor=actor)
        raise ValueError("not a suggestion operation")


class ShapeOperations(WriterOperations):
    """Execute admitted shape-set operations against detached Canvas layers."""

    asset = "shape_ops.js"
    reducer = "ozmaShapeEdit"

    def dispatch(self, operation, ids):
        return super().dispatch(operation, deepcopy(ids), None)

    def _event(self, record, operation, start, end, value):
        if record["subject"] != "shape-set":
            raise ValueError("not a shape operation")
        return {"type": operation, "ids": start}


def wire_writer_buttons(buttons, operations, selection):
    """Connect GTK4 or PyQt5 command buttons to a writer operations adapter."""

    for operation, button in buttons.items():

        def activate(_button=None, op=operation):
            selected = selection()
            if isinstance(selected, dict):
                operations.dispatch(
                    op,
                    selected["start"],
                    selected["end"],
                    selected.get("value"),
                )
            elif isinstance(selected, (tuple, list)):
                if len(selected) == 2:
                    operations.dispatch(op, selected[0], selected[1])
                elif len(selected) == 3:
                    operations.dispatch(op, selected[0], selected[1], selected[2])
                else:
                    raise ValueError(
                        "selection must be (start, end) or (start, end, value)"
                    )
            else:
                raise TypeError("unsupported selection")

        if hasattr(button, "connect"):
            button.connect("clicked", activate)
        elif hasattr(button, "clicked") and hasattr(button.clicked, "connect"):
            button.clicked.connect(activate)
        else:
            raise TypeError("unsupported command button")
