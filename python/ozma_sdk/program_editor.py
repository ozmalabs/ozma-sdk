"""Native, revision-bound editors for tree and rich-document models."""

from copy import deepcopy

from .widget_edit import propose_edit
from .widget_models import validate_model


class NativeEditor:
    """Build GTK4 or Qt5 editors whose changes require explicit commits."""

    def __init__(self, toolkit, model, *, commit=None):
        self.model = validate_model(model)
        self.toolkit = toolkit
        if toolkit not in ("gtk4", "qt5"):
            raise ValueError("toolkit must be gtk4 or qt5")
        if commit is not None and not callable(commit):
            raise ValueError("commit must be callable")
        self.commit = commit
        if self.model["type"] not in ("tree", "document"):
            raise ValueError("tree or document required")
        self.fields = {}
        self._entries = {}
        self._busy = False
        self._generation = 0
        self._paragraph_fields = {}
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
            self._layout = QtWidgets.QVBoxLayout(self.root)

        self._render()

    def _render(self):
        toolkit = self.toolkit
        commit = self.commit
        generation = self._generation
        if toolkit == "gtk4":
            from gi.repository import Gtk, Pango
        else:
            from PyQt5 import QtWidgets, QtGui

        def add(key, value, depth, style=None):
            label = (
                str(key[0])
                if style is None
                else f"Paragraph {key[0] + 1} run {key[1] + 1}"
            )
            writable = commit is not None
            multiline = style is not None and ("\n" in value or "\r" in value)
            if toolkit == "gtk4":
                if multiline:
                    field = Gtk.TextView()
                    field.get_buffer().set_text(value)
                    field.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
                    field.set_size_request(-1, 72)
                else:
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
                    if not multiline:
                        field.set_attributes(attrs)
                    else:
                        buf = field.get_buffer()
                        tag = buf.create_tag(
                            None,
                            weight=Pango.Weight.BOLD
                            if style["bold"]
                            else Pango.Weight.NORMAL,
                            style=Pango.Style.ITALIC
                            if style["italic"]
                            else Pango.Style.NORMAL,
                        )
                        buf.apply_tag(tag, *buf.get_bounds())
                if writable:
                    if multiline:
                        # Ctrl+Enter is handled by the key controller; ordinary Enter inserts a newline.
                        controller = Gtk.EventControllerKey.new()
                        controller.connect(
                            "key-pressed",
                            lambda _c, keyval, _keycode, state, f=field, k=key, g=generation: (
                                self._gtk_multiline_key(keyval, state, f, k, g)
                            ),
                        )
                        field.add_controller(controller)
                    else:
                        field.connect(
                            "activate",
                            lambda f, k=key: (
                                generation == self._generation
                                and self._submit(k, f.get_text())
                            ),
                        )
            else:
                if multiline:
                    field = QtWidgets.QPlainTextEdit(value)
                    field.setFixedHeight(72)
                else:
                    field = QtWidgets.QLineEdit(value)
                field.setAccessibleName(label)
                field.setReadOnly(not writable)
                if not multiline:
                    field.setTextMargins(depth * 16, 0, 0, 0)
                self._layout.addWidget(field)
                if style:
                    font = field.font()
                    font.setBold(style["bold"])
                    font.setItalic(style["italic"])
                    field.setFont(font)
                if writable:
                    if multiline:
                        shortcut = QtWidgets.QShortcut(
                            QtGui.QKeySequence("Ctrl+Return"), field
                        )
                        from PyQt5.QtCore import Qt

                        shortcut.setContext(Qt.WidgetShortcut)
                        shortcut.activated.connect(
                            lambda f=field, k=key: (
                                generation == self._generation
                                and self._submit(k, f.toPlainText())
                            )
                        )
                    else:
                        field.returnPressed.connect(
                            lambda f=field, k=key: (
                                generation == self._generation
                                and self._submit(k, f.text())
                            )
                        )
            self.fields[key] = field
            self._entries[key] = value
            if style is not None:
                self._paragraph_fields.setdefault(key[0], []).append(field)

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

    def _gtk_multiline_key(self, keyval, state, field, key, generation):
        from gi.repository import Gdk

        if (
            keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and state & Gdk.ModifierType.CONTROL_MASK
        ):
            if generation != self._generation:
                return True
            buf = field.get_buffer()
            text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            self._submit(key, text)
            return True
        return False

    def _submit(self, key, value):
        if (
            self._busy
            or self.commit is None
            or key not in self._entries
            or value == self._entries[key]
        ):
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
        self._accept(proposal, key, value)

    def _accept(self, proposal, key, value):
        self._busy = True
        try:
            expected = propose_edit(self.model, proposal, lambda _: True)
            returned = self.commit(deepcopy(proposal))
            if returned != expected:
                raise ValueError("edit not accepted")
            self.model = expected
            self._entries[key] = value
        except (ValueError, PermissionError):
            field = self.fields.get(key)
            if field is not None:
                if self.toolkit == "gtk4":
                    from gi.repository import Gtk

                    if isinstance(field, Gtk.TextView):
                        field.get_buffer().set_text(self._entries[key])
                    else:
                        field.set_text(self._entries[key])
                elif hasattr(field, "setPlainText"):
                    field.setPlainText(self._entries[key])
                else:
                    field.setText(self._entries[key])
        finally:
            self._busy = False

    def insert_paragraph(self, index, runs):
        proposal = {
            "revision": self.model["revision"],
            "op": "insert_paragraph",
            "paragraph": index,
            "value": deepcopy(runs),
        }
        self._structural(proposal)

    def format_selection(self, *, bold, italic):
        """Format the native document selection; edits require the commit callback."""
        if self.model["type"] != "document" or self.commit is None:
            raise ValueError("document formatting unavailable")
        prefix = 0
        selections = []
        for pi, para in enumerate(self.model["paragraphs"]):
            for ri, run in enumerate(para):
                field = self.fields[(pi, ri)]
                text = run["text"]
                bounds = None
                if self.toolkit == "gtk4":
                    if hasattr(field, "get_selection_bounds"):
                        current = field.get_text()
                        bounds = field.get_selection_bounds()
                    else:
                        buf = field.get_buffer()
                        current = buf.get_text(*buf.get_bounds(), True)
                        bounds = tuple(
                            it.get_offset() for it in buf.get_selection_bounds()
                        )
                else:
                    if hasattr(field, "textCursor"):
                        cursor = field.textCursor()
                        current = field.toPlainText()
                        if cursor.hasSelection():
                            bounds = (cursor.selectionStart(), cursor.selectionEnd())
                    else:
                        current = field.text()
                        if field.hasSelectedText():
                            bounds = (field.selectionStart(), field.selectionEnd())
                    if bounds:
                        raw = current.encode("utf-16-le")
                        bounds = tuple(
                            len(raw[: 2 * i].decode("utf-16-le")) for i in bounds
                        )
                if current != text:
                    raise ValueError("uncommitted native text")
                if bounds:
                    selections.append(tuple(prefix + i for i in bounds))
                prefix += len(text)
            prefix += 1
        if len(selections) != 1:
            raise ValueError("one native selection required")
        self.format_range(*selections[0], bold=bold, italic=italic)

    def format_range(self, start, end, *, bold, italic):
        """Submit a bounded, document-wide character range for explicit acceptance."""
        if self.model["type"] != "document" or self.commit is None:
            raise ValueError("document formatting unavailable")
        proposal = {
            "revision": self.model["revision"],
            "op": "format_range",
            "start": start,
            "end": end,
            "bold": bold,
            "italic": italic,
        }
        self._structural(proposal)

    def move_node(self, id, parent_id):
        def parent(nodes, target, current=None):
            for n in nodes:
                if n["id"] == target:
                    return current
                found = parent(n["children"], target, n["id"])
                if found is not ...:
                    return found
            return ...

        before = parent(self.model["nodes"], id)
        proposal = {
            "revision": self.model["revision"],
            "op": "move",
            "id": id,
            "before": before,
            "parent_id": parent_id,
        }
        self._structural(proposal)

    def _structural(self, proposal):
        if self._busy or not self.commit:
            raise ValueError("edit unavailable")
        self._busy = True
        try:
            expected = propose_edit(self.model, proposal, lambda _: True)
            if self.commit(deepcopy(proposal)) != expected:
                raise ValueError("edit not accepted")
            self.model = expected
            self._generation += 1
            self.fields.clear()
            self._entries.clear()
            self._paragraph_fields.clear()
            if self.toolkit == "gtk4":
                while child := self.root.get_first_child():
                    self.root.remove(child)
            else:
                while self._layout.count():
                    child = self._layout.takeAt(0).widget()
                    child.hide()
                    child.deleteLater()
            self._render()
        finally:
            self._busy = False
