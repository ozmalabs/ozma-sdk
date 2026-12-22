"""Read-only GTK4 widget tree translation into the shared intent compiler."""

from .widget_intent import compile_tree


def translate(root, app_id, *, bindings=None):
    """Translate a GTK4 widget tree without reading editable field contents."""
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    nodes = []
    used_ids = set()
    stack = [(root, None, 0)]
    while stack:
        widget, parent, depth = stack.pop()
        if depth >= 32 or len(nodes) >= 256:
            raise ValueError("widget tree exceeds budget")

        name = widget.get_name() or ""
        if not name or name == widget.__gtype__.name:
            name = f"widget-{len(nodes) + 1}"
        if name in used_ids:
            raise ValueError("duplicate widget name")
        used_ids.add(name)

        label = ""
        if isinstance(widget, Gtk.Window):
            role = "window"
            label = widget.get_title() or ""
        elif isinstance(widget, Gtk.Label):
            role, label = "label", widget.get_label() or ""
        elif isinstance(widget, Gtk.ToggleButton):
            role, label = "toggle", widget.get_label() or ""
        elif isinstance(widget, Gtk.Button):
            role = "button"
            child = widget.get_child()
            if isinstance(child, Gtk.Label):
                label = child.get_label() or ""
        elif isinstance(widget, Gtk.CheckButton):
            role = "toggle"
            label = widget.get_label() or ""
        elif isinstance(widget, Gtk.Entry):
            if widget.get_visibility():
                role = "text-input"
                label = widget.get_placeholder_text() or ""
            else:
                role = "unsupported"
        elif isinstance(
            widget, (Gtk.TextView, Gtk.SpinButton, Gtk.DropDown, Gtk.ComboBox)
        ):
            role = "unsupported"
        elif isinstance(
            widget, (Gtk.Box, Gtk.Grid, Gtk.Frame, Gtk.Stack, Gtk.ScrolledWindow)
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
                "enabled": bool(widget.get_sensitive()),
                "visible": bool(widget.get_visible()),
            }
        )

        if role in {"label", "button", "text-input", "toggle", "unsupported"}:
            continue
        children = []
        child = widget.get_first_child()
        while child is not None:
            if len(nodes) + len(stack) + len(children) >= 256:
                raise ValueError("widget tree exceeds budget")
            children.append(child)
            child = child.get_next_sibling()
        for child in reversed(children):
            stack.append((child, name, depth + 1))

    return compile_tree(app_id, nodes, bindings)
