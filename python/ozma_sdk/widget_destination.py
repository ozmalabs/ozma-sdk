"""UI-thread receiver for an authenticated stream of reviewed widget records."""

from .widget_stream import apply
from .widget_intent import PROFILE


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
            len(before) != len(after)
            or old["controls"] != new["controls"]
            or self.records["application"]["tasks"] != records["application"]["tasks"]
        ):
            return False
        gtk = hasattr(self.root, "get_first_child")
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
            if a["enabled"] != b["enabled"]:
                changes.append((w.set_sensitive if gtk else w.setEnabled, b["enabled"]))
            if a["visible"] != b["visible"]:
                changes.append((w.set_visible if gtk else w.setVisible, b["visible"]))
        for setter, value in changes:
            setter(value)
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
