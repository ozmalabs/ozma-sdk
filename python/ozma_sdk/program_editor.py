"""Native, revision-bound editors for tree and rich-document models."""

from copy import deepcopy

from .widget_edit import propose_edit
from .widget_models import validate_model


class NativeEditor:
    """Build a read-only GTK4 or Qt5 editor, optionally authorizing Enter edits.

    ``root`` is the toolkit widget. ``fields`` maps tree node IDs and document
    (paragraph, run) coordinates to their native editable fields.
    """

    def __init__(self, toolkit, model, *, commit=None):
        self.model = validate_model(model)
        self.toolkit = toolkit
        if toolkit not in ("gtk4", "qt5"):
            raise ValueError("toolkit must be gtk4 or qt5")
        if commit is not None and not callable(commit):
            raise ValueError("commit must be callable")
        self.commit = commit
        self.fields = {}
        if self.model["type"] not in ("tree", "document"):
            raise ValueError("tree or document required")
        self._busy = False
        self._entries = {}
        if toolkit == "gtk4":
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk, Pango

            Gtk.init()
            self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        else:
            from PyQt5 import QtWidgets

            self._qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
                []
            )
            self.root = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(self.root)

        def add(key, value, depth, style=None):
            label = (
                str(key[0])
                if style is None
                else f"Paragraph {key[0] + 1} run {key[1] + 1}"
            )
            writable = commit is not None and "\n" not in value and "\r" not in value
            if toolkit == "gtk4":
                field = Gtk.Entry(text=value)
                field.set_margin_start(depth * 16)
                field.set_editable(writable)
                field.update_property([Gtk.AccessibleProperty.LABEL], [label])
                self.root.append(field)
                if style:
                    attrs = Pango.AttrList()
                    if style["bold"]:
                        attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
                    if style["italic"]:
                        attrs.insert(Pango.attr_style_new(Pango.Style.ITALIC))
                    field.set_attributes(attrs)
                if writable:
                    field.connect(
                        "activate", lambda entry: self._submit(key, entry.get_text())
                    )
            else:
                field = QtWidgets.QLineEdit(value)
                field.setAccessibleName(label)
                field.setReadOnly(not writable)
                field.setTextMargins(depth * 16, 0, 0, 0)
                layout.addWidget(field)
                if style:
                    font = field.font()
                    font.setBold(style["bold"])
                    font.setItalic(style["italic"])
                    field.setFont(font)
                if writable:
                    field.returnPressed.connect(lambda: self._submit(key, field.text()))
            self.fields[key] = field
            self._entries[key] = value

        if self.model["type"] == "tree":

            def walk(items, depth):
                for node in items:
                    add((node["id"],), node["label"], depth)
                    walk(node["children"], depth + 1)

            walk(self.model["nodes"], 0)
        else:
            for pi, para in enumerate(self.model["paragraphs"]):
                for ri, run in enumerate(para):
                    add((pi, ri), run["text"], 0, run)

    def _submit(self, key, value):
        if self._busy or self.commit is None or value == self._entries[key]:
            return
        old = self._entries[key]
        proposal = {"revision": self.model["revision"]}
        if len(key) == 1:
            proposal.update(op="rename", id=key[0], before=old, value=value)
        else:
            p, r = key
            run = self.model["paragraphs"][p][r]
            proposal.update(
                op="replace_run",
                paragraph=p,
                run=r,
                before=run,
                value=dict(run, text=value),
            )
        self._busy = True
        try:
            expected = propose_edit(self.model, proposal, lambda _: True)
            if self.commit(deepcopy(proposal)) != expected:
                raise ValueError("edit not accepted")
            self.model = expected
            self._entries[key] = value
        except (ValueError, PermissionError):
            field = self.fields[key]
            if self.toolkit == "gtk4":
                field.set_text(old)
            else:
                field.setText(old)
        finally:
            self._busy = False
