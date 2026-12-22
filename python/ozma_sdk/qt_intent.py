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
                QtWidgets.QSlider,
                QtWidgets.QDial,
                QtWidgets.QProgressBar,
                QtWidgets.QListWidget,
                QtWidgets.QTreeWidget,
                QtWidgets.QTableWidget,
                QtWidgets.QMenu,
            ),
        ):
            if isinstance(widget, (QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)):
                role = "text-area"
            elif isinstance(widget, QtWidgets.QMenu):
                role = "menu"
            elif isinstance(widget, QtWidgets.QComboBox):
                role = "choice"
            elif isinstance(widget, (QtWidgets.QSlider, QtWidgets.QDial)):
                role = "range"
            elif isinstance(widget, QtWidgets.QProgressBar):
                role = "progress"
            elif isinstance(widget, QtWidgets.QListWidget):
                role = "list"
            elif isinstance(widget, QtWidgets.QTreeWidget):
                role = "tree"
            elif isinstance(widget, QtWidgets.QTableWidget):
                role = "table"
            else:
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
        if role not in {"window", "group"}:
            continue
        children = [
            child for child in widget.children() if isinstance(child, QtWidgets.QWidget)
        ]
        layout = widget.layout()
        if isinstance(layout, QtWidgets.QBoxLayout) and layout.count() == len(children):
            ordered = [layout.itemAt(i).widget() for i in range(layout.count())]
            if set(ordered) == set(children):
                children = ordered
        if len(children) + len(stack) + len(nodes) > 256:
            raise ValueError("widget tree exceeds budget")
        for child in reversed(children):
            stack.append((child, name, depth + 1))

    return compile_tree(app_id, nodes, bindings)


def render(records, *, dispatch=None):
    """Render validated widget-import records into an inert PyQt5 tree."""
    from .widget_intent import validate_records

    records = validate_records(records)
    from PyQt5 import QtWidgets, QtCore

    nodes = records["intent"]["extensions"]["org.ozma.widget-import/1"]["nodes"]
    widgets = {}
    root = None
    for node in nodes:
        role, key, label = node["role"], node["id"], node["label"]
        if role == "window":
            widget = QtWidgets.QDialog()
            widget.setWindowTitle(label)
        elif role == "group":
            widget = QtWidgets.QWidget()
            widget.setLayout(QtWidgets.QVBoxLayout())
        elif role == "label":
            widget = QtWidgets.QLabel()
            widget.setTextFormat(QtCore.Qt.PlainText)
            widget.setText(label)
        elif role == "button":
            widget = QtWidgets.QPushButton(label)
        elif role == "toggle":
            widget = QtWidgets.QCheckBox(label)
        elif role == "text-input":
            widget = QtWidgets.QLineEdit()
            widget.setPlaceholderText(label)
        elif role == "text-area":
            widget = QtWidgets.QTextEdit()
        elif role == "choice":
            widget = QtWidgets.QComboBox()
        elif role == "range":
            widget = QtWidgets.QSlider()
        elif role == "progress":
            widget = QtWidgets.QProgressBar()
        elif role == "list":
            widget = QtWidgets.QListWidget()
        elif role == "tree":
            widget = QtWidgets.QTreeWidget()
        elif role == "table":
            widget = QtWidgets.QTableWidget()
        elif role == "menu":
            widget = QtWidgets.QMenu()
        else:
            raise ValueError("unsupported Qt role: " + role)
        widget.setObjectName(key)
        if role in ("button", "toggle", "text-input"):
            widget.setAccessibleName(label or key)
        widget.setEnabled(node["enabled"])
        widgets[key] = widget
        parent_id = node["parent"]
        if parent_id is None:
            root = widget
        else:
            parent = widgets[parent_id]
            layout = parent.layout()
            if layout is None:
                layout = QtWidgets.QVBoxLayout(parent)
            layout.addWidget(widget)
        widget.setVisible(node["visible"])
    if dispatch is not None:
        roles = {n["id"]: n["role"] for n in nodes}
        for control in records["intent"].get("controls", []):
            key, w = control["id"], widgets[control["id"]]
            role = roles[key]
            if role == "button":
                w.clicked.connect(lambda _checked=False, k=key: dispatch(k, None))
            elif role == "toggle":
                w.toggled.connect(lambda value, k=key: dispatch(k, value))
            elif role == "text-input":
                w.returnPressed.connect(
                    lambda obj=w, k=key: (
                        dispatch(k, obj.text())
                        if obj.echoMode() == obj.Normal
                        else None
                    )
                )
    return root


def watch(root, app_id, emit, *, bindings=None, interval_ms=250):
    from PyQt5 import QtCore
    from .widget_stream import Observer

    if type(interval_ms) is not int or not 50 <= interval_ms <= 60000:
        raise ValueError("invalid interval")
    observer = Observer(lambda: translate(root, app_id, bindings=bindings), emit)
    observer.tick()
    timer = QtCore.QTimer(root)
    timer.setInterval(interval_ms)
    immediate = QtCore.QTimer(root)
    immediate.setSingleShot(True)

    class Filter(QtCore.QObject):
        def eventFilter(self, obj, event):
            if (
                event.type()
                in (
                    QtCore.QEvent.EnabledChange,
                    QtCore.QEvent.Show,
                    QtCore.QEvent.Hide,
                    QtCore.QEvent.LayoutRequest,
                    QtCore.QEvent.ChildAdded,
                    QtCore.QEvent.ChildRemoved,
                    QtCore.QEvent.WindowTitleChange,
                    QtCore.QEvent.UpdateRequest,
                )
                and not immediate.isActive()
            ):
                immediate.start(0)
            return False

    watcher = Filter(root)
    from PyQt5 import QtWidgets

    def attach():
        stack = [root]
        count = 0
        while stack and count < 256:
            w = stack.pop()
            count += 1
            w.installEventFilter(watcher)
            if type(w) is QtWidgets.QWidget or isinstance(
                w, (QtWidgets.QGroupBox, QtWidgets.QDialog, QtWidgets.QMainWindow)
            ):
                stack.extend(
                    child
                    for child in w.children()
                    if isinstance(child, QtWidgets.QWidget)
                )

    attach()

    def tick():
        try:
            if observer.tick():
                attach()
        except Exception:
            import logging

            stop()
            logging.getLogger(__name__).error(
                "Qt observation stopped; resnapshot required"
            )

    timer.timeout.connect(tick)
    immediate.timeout.connect(tick)
    timer.start()
    stopped = False

    def stop():
        nonlocal stopped
        if stopped:
            return
        stopped = True
        timer.stop()
        timer.deleteLater()
        watcher.deleteLater()
        immediate.stop()
        immediate.deleteLater()

    return stop
