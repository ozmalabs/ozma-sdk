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
        elif _role(widget, Gtk):
            role = _role(widget, Gtk)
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

        if role not in {"window", "group"}:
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


def _role(widget, Gtk):
    if isinstance(widget, Gtk.TextView):
        return "text-area"
    if isinstance(widget, (Gtk.DropDown, Gtk.ComboBox)):
        return "choice"
    if isinstance(widget, Gtk.Scale):
        return "range"
    if isinstance(widget, Gtk.ProgressBar):
        return "progress"
    if isinstance(widget, Gtk.ListBox):
        return "list"
    if isinstance(widget, Gtk.TreeView):
        return "tree"
    if isinstance(widget, Gtk.ColumnView):
        return "table"
    if isinstance(widget, Gtk.PopoverMenu):
        return "menu"
    return None


def render(records, *, dispatch=None):
    """Render validated widget-import records into an inert GTK4 widget tree."""
    from .widget_intent import validate_records

    records = validate_records(records)
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    nodes = records["intent"]["extensions"]["org.ozma.widget-import/1"]["nodes"]
    widgets = {}
    root = None
    for node in nodes:
        role, key, label = node["role"], node["id"], node["label"]
        if role == "window":
            widget = Gtk.Window(title=label)
        elif role == "group":
            widget = Gtk.Box()
        elif role == "label":
            widget = Gtk.Label(label=label)
        elif role == "button":
            widget = Gtk.Button(label=label)
        elif role == "toggle":
            widget = Gtk.CheckButton(label=label)
        elif role == "text-input":
            widget = Gtk.Entry(placeholder_text=label)
        elif role == "text-area":
            widget = Gtk.TextView()
        elif role == "choice":
            widget = Gtk.DropDown()
        elif role == "range":
            widget = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        elif role == "progress":
            widget = Gtk.ProgressBar()
        elif role == "list":
            widget = Gtk.ListBox()
        elif role == "tree":
            widget = Gtk.TreeView()
        elif role == "table":
            widget = Gtk.ColumnView()
        else:
            raise ValueError("unsupported GTK role: " + role)
        widget.set_name(key)
        if role in ("button", "toggle", "text-input"):
            widget.update_property([Gtk.AccessibleProperty.LABEL], [label or key])
        widget.set_sensitive(node["enabled"])
        widget.set_visible(node["visible"])
        widgets[key] = widget
        if node["parent"] is None:
            root = widget
        else:
            parent = widgets[node["parent"]]
            if isinstance(parent, Gtk.Window) and parent.get_child() is not None:
                raise ValueError("GTK window requires one child")
            if isinstance(parent, Gtk.Window):
                parent.set_child(widget)
            elif isinstance(parent, Gtk.Box):
                parent.append(widget)
            elif isinstance(parent, Gtk.ListBox):
                parent.append(widget)
            elif isinstance(parent, Gtk.Frame):
                parent.set_child(widget)
    if dispatch is not None:
        roles = {n["id"]: n["role"] for n in nodes}
        for control in records["intent"].get("controls", []):
            w, role = widgets[control["id"]], roles[control["id"]]
            if role == "button":
                w.connect("clicked", lambda _w, k=control["id"]: dispatch(k, None))
            elif role == "toggle":
                w.connect(
                    "toggled",
                    lambda obj, k=control["id"]: dispatch(k, obj.get_active()),
                )
            elif role == "text-input":
                w.connect(
                    "activate",
                    lambda obj, k=control["id"]: (
                        dispatch(k, obj.get_text()) if obj.get_visibility() else None
                    ),
                )
    return root


def watch(root, app_id, emit, *, bindings=None, interval_ms=250):
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib
    from .widget_stream import Observer

    if type(interval_ms) is not int or not 50 <= interval_ms <= 60000:
        raise ValueError("invalid interval")
    observer = Observer(lambda: translate(root, app_id, bindings=bindings), emit)
    observer.tick()

    def tick():
        try:
            observer.tick()
        except Exception:
            import logging

            logging.getLogger(__name__).error(
                "GTK observation stopped; resnapshot required"
            )
            return False
        return True

    connections = []
    pending = None
    stopped = False

    def changed(*_):
        nonlocal pending
        if pending is None and not stopped:
            pending = GLib.idle_add(flush)

    def flush():
        nonlocal pending
        pending = None
        if not stopped and not tick():
            stop()
        return False

    def attach():
        from gi.repository import Gtk

        for widget, handler in connections:
            widget.disconnect(handler)
        connections.clear()
        stack = [root]
        while stack and len(connections) < 256:
            w = stack.pop()
            connections.append((w, w.connect("notify", changed)))
            if isinstance(
                w,
                (
                    Gtk.Window,
                    Gtk.Box,
                    Gtk.Grid,
                    Gtk.Frame,
                    Gtk.Stack,
                    Gtk.ScrolledWindow,
                ),
            ):
                child = w.get_first_child()
                while child is not None and len(stack) < 256:
                    stack.append(child)
                    child = child.get_next_sibling()

    def fallback():
        if not tick():
            stop()
            return False
        attach()
        return True

    def stop():
        nonlocal stopped
        if stopped:
            return
        stopped = True
        GLib.source_remove(source)
        if pending is not None:
            GLib.source_remove(pending)
        for widget, handler in connections:
            widget.disconnect(handler)
        connections.clear()

    attach()
    source = GLib.timeout_add(interval_ms, fallback)
    return stop
