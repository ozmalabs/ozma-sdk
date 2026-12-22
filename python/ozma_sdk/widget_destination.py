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

    def receive(self, frame):
        if self.busy:
            raise RuntimeError("recursive widget update")
        self.busy = True
        try:
            records = apply(self.records, frame)
            if records["application"]["app_id"] != self.app_id:
                raise ValueError("wrong application")
            generation = self.generation + 1
            handler = self.factory(records) if self.factory else None

            def dispatch(key, value):
                if not self.busy and generation == self.generation and handler:
                    try:
                        return handler(key, value)
                    except PermissionError:
                        return None

            root = self.toolkit.render(records, dispatch=dispatch if handler else None)
            if self.root is not None and self.allowed:
                self._preserve(root, records)
            self.mount(self.root, root)
            self.root = root
            self.records = records
            self.generation = generation
        finally:
            self.busy = False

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
