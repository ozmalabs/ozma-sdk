"""Read-only Qt Widgets tree translation into the shared intent compiler."""

from .widget_intent import compile_tree


def translate(root, app_id, *, bindings=None):
    """Translate a PyQt/PySide widget tree without reading editable contents."""
    from importlib import import_module

    library = next(
        (
            c.__module__
            for c in type(root).__mro__
            if c.__module__
            in ("PyQt5.QtWidgets", "PyQt6.QtWidgets", "PySide6.QtWidgets")
        ),
        None,
    )
    if not library:
        raise TypeError("Qt Widgets root required")
    QtWidgets = import_module(library)

    nodes = []
    used_ids = set()
    stack = [(root, None, 0)]
    while stack:
        widget, parent, depth = stack.pop()
        if depth >= 32 or len(nodes) >= 256:
            raise ValueError("widget tree exceeds budget")

        name = widget.objectName() or ""
        if not name:
            name = f"widget-{len(nodes) + 1}"
        if name in used_ids:
            raise ValueError("duplicate widget name")
        used_ids.add(name)

        label = ""
        if isinstance(widget, QtWidgets.QMainWindow) or isinstance(
            widget, QtWidgets.QDialog
        ):
            role, label = "window", widget.windowTitle() or ""
        elif isinstance(widget, QtWidgets.QLabel):
            role, label = "label", widget.text() or ""
        elif isinstance(widget, QtWidgets.QAbstractButton):
            if widget.isCheckable():
                role = "toggle"
            else:
                role = "button"
            label = widget.text() or ""
        elif isinstance(widget, QtWidgets.QLineEdit):
            normal_mode = (
                QtWidgets.QLineEdit.EchoMode.Normal
                if hasattr(QtWidgets.QLineEdit, "EchoMode")
                else QtWidgets.QLineEdit.Normal
            )
            role = "unsupported" if widget.echoMode() != normal_mode else "text-input"
            if role == "text-input":
                label = widget.placeholderText() or ""
        elif isinstance(
            widget,
            (
                QtWidgets.QTextEdit,
                QtWidgets.QPlainTextEdit,
                QtWidgets.QComboBox,
                QtWidgets.QSpinBox,
                QtWidgets.QDoubleSpinBox,
            ),
        ):
            role = "unsupported"
        elif type(widget) is QtWidgets.QWidget or isinstance(
            widget, QtWidgets.QGroupBox
        ):
            role = "group"
        else:
            role = "unsupported"

        nodes.append(
            {
                "id": name,
                "parent": parent,
                "role": role,
                "label": label,
                "enabled": bool(widget.isEnabled()),
                "visible": bool(widget.isVisible()),
            }
        )
        if role in {"label", "button", "toggle", "text-input", "unsupported"}:
            continue
        children = [
            child for child in widget.children() if isinstance(child, QtWidgets.QWidget)
        ]
        if len(children) + len(stack) + len(nodes) > 256:
            raise ValueError("widget tree exceeds budget")
        for child in reversed(children):
            stack.append((child, name, depth + 1))

    return compile_tree(app_id, nodes, bindings)
