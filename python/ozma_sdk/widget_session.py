"""Explicit local handoff for named, non-password single-line drafts.

Keep this state in the trusted UI process. It is never embedded in intent or deltas.
"""

from .widget_intent import PROFILE, validate_records


class Drafts:
    def __init__(self, records, allowed):
        records = validate_records(records)
        self.revision = records["application"]["revision"]
        self.allowed = frozenset(allowed)
        nodes = records["intent"]["extensions"][PROFILE]["nodes"]
        if not self.allowed <= {
            n["id"]
            for n in nodes
            if n["role"] == "text-input"
            and n["visible"]
            and n["enabled"]
            and not n["id"].startswith("widget-")
        }:
            raise ValueError("explicit visible entry IDs required")
        self.values = {}

    def capture(self, records, widgets):
        self._check(records, widgets)
        values = {}
        for key, w in widgets.items():
            if hasattr(w, "get_visibility"):
                text = w.get_text()
                bounds = w.get_selection_bounds() or (w.get_position(),) * 2
                focus = w.get_root().get_focus() if w.get_root() else None
                focused = bool(focus and (focus == w or focus.is_ancestor(w)))
            else:
                text = w.text()
                focused = w.hasFocus()

                def point(n):
                    return len(text.encode("utf-16-le")[: 2 * n].decode("utf-16-le"))

                start = point(
                    w.selectionStart() if w.hasSelectedText() else w.cursorPosition()
                )
                bounds = (start, start + len(w.selectedText()))
            if len(text) > 65536:
                raise ValueError("draft too large")
            values[key] = (text, *bounds, focused)
        self.values = values

    def _check(self, records, widgets):
        if (
            validate_records(records)["application"]["revision"] != self.revision
            or widgets.keys() != self.allowed
        ):
            raise ValueError("stale draft scope")
        for key, w in widgets.items():
            if hasattr(w, "get_visibility"):
                if (
                    w.get_name() != key
                    or not w.get_visibility()
                    or not w.is_sensitive()
                    or not w.get_visible()
                ):
                    raise PermissionError("private or inactive field")
            elif (
                w.objectName() != key
                or w.echoMode() != w.Normal
                or not w.isEnabled()
                or not w.isVisible()
            ):
                raise PermissionError("private or inactive field")

    def restore(self, records, widgets):
        self._check(records, widgets)
        if self.values.keys() != self.allowed:
            raise ValueError("no matching drafts")
        for key, w in widgets.items():
            gtk = hasattr(w, "get_visibility")
            text = self.values[key][0]
            if gtk:
                if len(text) > (w.get_max_length() or 65535):
                    raise ValueError("draft too long")
            elif len(text.encode("utf-16-le")) // 2 > w.maxLength():
                raise ValueError("draft too long")
            existing = w.get_text() if gtk else w.text()
            if existing and existing != self.values[key][0]:
                raise ValueError("conflicting draft")
        for key, w in widgets.items():
            text, start, end, focused = self.values[key]
            if hasattr(w, "get_visibility"):
                w.set_text(text)
                if focused:
                    w.grab_focus()
                w.select_region(start, end)
            else:

                def units(n):
                    return len(text[:n].encode("utf-16-le")) // 2

                w.setText(text)
                if focused:
                    w.setFocus()
                w.setSelection(units(start), units(end) - units(start))
            if (w.get_text() if hasattr(w, "get_visibility") else w.text()) != text:
                raise ValueError("destination truncated draft")
        self.values.clear()
