"""UI-thread receiver for an authenticated stream of reviewed widget records."""

from .widget_intent import PROFILE
from .widget_stream import apply


class Destination:
    def __init__(self, toolkit, app_id, *, mount, dispatch_factory=None, preserve=()):
        self.allowed = frozenset(preserve)
        self.toolkit = toolkit
        self.app_id = app_id
        self.mount = mount
        self.factory = dispatch_factory
        self.records = None
        self.root = None
        self.generation = 0
        self.busy = False
        self.handler = None

    def receive(self, frame):
        if self.busy:
            raise RuntimeError("recursive widget update")
        self.busy = True
        try:
            records = apply(self.records, frame)
            if records["application"]["app_id"] != self.app_id:
                raise ValueError("wrong application")
            handler = self.factory(records) if self.factory else None
            if self.root is not None and self._patch(records):
                self.handler = handler
                self.records = records
                return
            generation = self.generation + 1

            def dispatch(key, value):
                if not self.busy and generation == self.generation and self.handler:
                    try:
                        return self.handler(key, value)
                    except PermissionError:
                        return None

            root = self.toolkit.render(
                records, dispatch=dispatch if self.factory else None
            )
            if self.root is not None and self.allowed:
                self._preserve(root, records)
            self.mount(self.root, root)
            self.root = root
            self.handler = handler
            self.records = records
            self.generation = generation
        finally:
            self.busy = False

    def _patch(self, records):
        old = self.records["intent"]
        new = records["intent"]
        before = old["extensions"][PROFILE]["nodes"]
        after = new["extensions"][PROFILE]["nodes"]
        if (
            old["controls"] != new["controls"]
            or self.records["application"]["tasks"] != records["application"]["tasks"]
        ):
            return False
        gtk = hasattr(self.root, "get_first_child")
        if [(n["id"], n["parent"]) for n in before] != [
            (n["id"], n["parent"]) for n in after
        ]:
            return self._structure(before, after, gtk)
        widgets = {}
        stack = [self.root]
        while stack:
            w = stack.pop()
            name = w.get_name() if gtk else w.objectName()
            widgets[name] = w
            if gtk:
                child = w.get_first_child()
                while child:
                    stack.append(child)
                    child = child.get_next_sibling()
            else:
                stack.extend(
                    c
                    for c in w.children()
                    if hasattr(c, "isWidgetType") and c.isWidgetType()
                )
        changes = []
        for a, b in zip(before, after):
            if any(a[k] != b[k] for k in ("id", "role", "parent")):
                return False
            if a == b:
                continue
            w = widgets.get(b["id"])
            role = b["role"]
            if w is None:
                return False
            if a["label"] != b["label"]:
                setters = {
                    "label": ("set_text", "setText"),
                    "button": ("set_label", "setText"),
                    "toggle": ("set_label", "setText"),
                    "window": ("set_title", "setWindowTitle"),
                    "text-input": ("set_placeholder_text", "setPlaceholderText"),
                }
                if role not in setters:
                    return False
                changes.append((getattr(w, setters[role][0 if gtk else 1]), b["label"]))
                if role in ("button", "toggle", "text-input"):
                    if gtk:
                        from gi.repository import Gtk

                        def accessible(label, widget=w):
                            widget.update_property(
                                [Gtk.AccessibleProperty.LABEL], [label]
                            )
                    else:
                        accessible = w.setAccessibleName
                    changes.append((accessible, b["label"] or b["id"]))
            if a["enabled"] != b["enabled"]:
                changes.append((w.set_sensitive if gtk else w.setEnabled, b["enabled"]))
            if a["visible"] != b["visible"]:
                changes.append((w.set_visible if gtk else w.setVisible, b["visible"]))
        for setter, value in changes:
            setter(value)
        return True

    def _structure(self, before, after, gtk):
        """Reconcile named box children without replacing bound widgets."""
        old = {n["id"]: n for n in before}
        new = {n["id"]: n for n in after}
        if before[0] != after[0] or before[0]["role"] != "group":
            return False
        for n in before + after:
            if n["id"].startswith("widget-") or n["role"] not in (
                "group",
                "label",
                "button",
                "toggle",
                "text-input",
            ):
                return False
        for key in old.keys() & new.keys():
            if dict(old[key], parent=new[key]["parent"]) != new[key]:
                return False
        if any(
            (old.get(k) or new[k])["role"] not in ("label", "group")
            for k in old.keys() ^ new.keys()
        ):
            return False
        if gtk:
            from gi.repository import Gtk
        else:
            from PyQt5 import QtCore
            from PyQt5 import QtWidgets as Q
        widgets = {before[0]["id"]: self.root}
        for n in before:
            if n["role"] != "group":
                continue
            parent = widgets.get(n["id"])
            if parent is None:
                return False
            if gtk:
                child = parent.get_first_child()
                children = []
                while child:
                    children.append(child)
                    child = child.get_next_sibling()
                ids = [c.get_name() for c in children]
            else:
                layout = parent.layout()
                children = [layout.itemAt(i).widget() for i in range(layout.count())]
                ids = [c.objectName() for c in children]
            if ids != [c["id"] for c in before if c["parent"] == n["id"]]:
                return False
            widgets.update(zip(ids, children))
        for key in new.keys() - old.keys():
            n = new[key]
            group = n["role"] == "group"
            if gtk:
                w = (
                    Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                    if group
                    else Gtk.Label(label=n["label"])
                )
                w.set_name(key)
                w.set_sensitive(n["enabled"])
            else:
                if group:
                    w = Q.QWidget()
                    w.setLayout(Q.QVBoxLayout())
                else:
                    w = Q.QLabel()
                    w.setTextFormat(QtCore.Qt.PlainText)
                    w.setText(n["label"])
                w.setObjectName(key)
                w.setEnabled(n["enabled"])
            widgets[key] = w
        # Detach moved descendants first, including when ancestry reverses.
        for n in reversed(before[1:]):
            k = n["id"]
            parent = widgets[n["parent"]]
            w = widgets[k]
            if k not in new or new[k]["parent"] != n["parent"]:
                if gtk:
                    parent.remove(w)
                else:
                    parent.layout().removeWidget(w)
                    w.hide()
                    w.setParent(None)
                    if k not in new:
                        w.deleteLater()
        previous = {}
        positions = {}
        last_focus = None
        for n in after[1:]:
            k = n["id"]
            p = n["parent"]
            parent = widgets[p]
            w = widgets[k]
            if gtk:
                if w.get_parent() is None:
                    parent.insert_child_after(w, previous.get(p))
                elif w.get_prev_sibling() != previous.get(p):
                    parent.reorder_child_after(w, previous.get(p))
                previous[p] = w
                w.set_visible(n["visible"])
            else:
                layout = parent.layout()
                index = positions.get(p, 0)
                positions[p] = index + 1
                if layout.indexOf(w) != index:
                    layout.insertWidget(index, w)
                w.setVisible(n["visible"])
                if w.focusPolicy() & QtCore.Qt.TabFocus:
                    if last_focus is not None:
                        Q.QWidget.setTabOrder(last_focus, w)
                    last_focus = w
        return True

    def _preserve(self, root, records):
        def entries(tree, document):
            nodes = document["intent"]["extensions"][PROFILE]["nodes"]
            active = {}
            for n in nodes:
                active[n["id"]] = (
                    n["enabled"] and n["visible"] and active.get(n["parent"], True)
                )
            ids = {
                n["id"]
                for n in nodes
                if n["id"] in self.allowed
                and active[n["id"]]
                and n["role"] in ("text-input", "toggle")
                and not n["id"].startswith("widget-")
            }
            found = {}
            stack = [tree]
            while stack:
                w = stack.pop()
                if hasattr(w, "get_first_child"):
                    name = w.get_name()
                    if name in ids:
                        found[name] = w
                        continue
                    child = w.get_first_child()
                    while child:
                        stack.append(child)
                        child = child.get_next_sibling()
                else:
                    name = w.objectName()
                    if name in ids:
                        found[name] = w
                        continue
                    stack.extend(
                        c
                        for c in w.children()
                        if hasattr(c, "isWidgetType") and c.isWidgetType()
                    )
            return found

        old = entries(self.root, self.records)
        new = entries(root, records)
        for key in old.keys() & new.keys():
            a, b = old[key], new[key]
            if type(a) != type(b):
                continue
            if (
                hasattr(a, "get_visibility")
                and a.get_visibility()
                and b.get_visible()
                and b.is_sensitive()
            ):
                b.set_text(a.get_text())
                bounds = a.get_selection_bounds() or (a.get_position(),) * 2
                b.select_region(*bounds)
            elif (
                hasattr(a, "echoMode")
                and a.echoMode() == a.Normal
                and b.isVisible()
                and b.isEnabled()
            ):
                b.setText(a.text())
                if a.hasSelectedText():
                    b.setSelection(
                        a.selectionStart(),
                        len(a.selectedText().encode("utf-16-le")) // 2,
                    )
                else:
                    b.setCursorPosition(a.cursorPosition())
            elif hasattr(a, "get_active"):
                b.set_active(a.get_active())
            elif hasattr(a, "isChecked"):
                b.setChecked(a.isChecked())
