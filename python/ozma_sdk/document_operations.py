"""Native, intent-gated grid operations executed by JavaScriptCore."""

import json
from copy import deepcopy
from pathlib import Path

from .delivery_intent import OPERATIONS, verify


class GridOperations:
    """Execute the shared grid_ops.js with detached JSON input and output."""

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
            .joinpath("grid_ops.js")
            .read_text(encoding="utf-8")
        )
        self._context.evaluate(source, -1)
        self._check_exception()

    def _check_exception(self):
        error = self._context.get_exception()
        if error:
            self._context.clear_exception()
            raise ValueError(str(error))

    def dispatch(self, operation, row, column, end_row=None, end_column=None):
        if self._busy:
            raise RuntimeError("recursive grid operation")
        self._busy = True
        try:
            return self._dispatch(operation, row, column, end_row, end_column)
        finally:
            self._busy = False

    def _dispatch(self, operation, row, column, end_row, end_column):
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
        if record["subject"] != "cell-range":
            raise ValueError("not a grid operation")
        task = self.app["application"]["tasks"]["surface." + record["id"]]
        event = {"type": operation, "row": row, "column": column}
        event["endRow"] = row if end_row is None else end_row
        event["endColumn"] = column if end_column is None else end_column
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
        function = self._context.get_value("ozmaGridEdit")
        result = function.function_call([data_value, event_value])
        self._check_exception()
        if result is None:
            raise ValueError("grid operation returned no result")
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


def wire_grid_buttons(buttons, operations, selection):
    """Connect GTK4 or PyQt5 command buttons to an operations adapter."""
    for operation, button in buttons.items():

        def activate(_button=None, op=operation):
            selected = selection()
            if isinstance(selected, dict):
                operations.dispatch(
                    op,
                    selected["row"],
                    selected["column"],
                    selected.get("endRow"),
                    selected.get("endColumn"),
                )
            else:
                operations.dispatch(op, *selected)

        if hasattr(button, "connect"):
            button.connect("clicked", activate)
        elif hasattr(button, "clicked") and hasattr(button.clicked, "connect"):
            button.clicked.connect(activate)
        else:
            raise TypeError("unsupported command button")
