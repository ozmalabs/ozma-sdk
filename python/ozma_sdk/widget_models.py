"""Small, explicit, bounded display models for native toolkit widgets.

Models are plain mappings with a ``type`` discriminator and an integer
``revision``.  No strings in a model are interpreted as markup or code.
"""

MAX_ITEMS = 512
MAX_DEPTH = 24
MAX_TEXT = 4096


def _text(value):
    if not isinstance(value, str) or len(value) > MAX_TEXT or "\0" in value:
        raise ValueError("invalid model text")
    return value


def _revision(m):
    n = m.get("revision")
    if type(n) is not int or not 0 <= n <= 2**63 - 1:
        raise ValueError("invalid model revision")


def validate_model(model):
    """Validate and return an immutable-by-convention copy of a model."""
    if not isinstance(model, dict) or not isinstance(model.get("type"), str):
        raise ValueError("invalid model")
    _revision(model)
    kind = model["type"]
    if kind == "table":
        if set(model) != {"type", "revision", "columns", "rows"}:
            raise ValueError("invalid table fields")
        cols, rows = model["columns"], model["rows"]
        if (
            not isinstance(cols, list)
            or not 1 <= len(cols) <= 128
            or not isinstance(rows, list)
            or len(rows) > MAX_ITEMS
        ):
            raise ValueError("invalid table bounds")
        if len(cols) * (len(rows) + 1) > 2048 or any(
            not isinstance(c, str) for c in cols
        ):
            raise ValueError("invalid columns")
        for row in rows:
            if not isinstance(row, list) or len(row) != len(cols):
                raise ValueError("invalid row")
            for cell in row:
                _text(cell)
        return {
            "type": kind,
            "revision": model["revision"],
            "columns": list(map(_text, cols)),
            "rows": [list(r) for r in rows],
        }
    if kind == "tree":
        if set(model) != {"type", "revision", "nodes"} or not isinstance(
            model["nodes"], list
        ):
            raise ValueError("invalid tree")
        count = [0]
        seen = set()

        def nodes(items, depth):
            if depth > MAX_DEPTH:
                raise ValueError("tree too deep")
            out = []
            for n in items:
                count[0] += 1
                if (
                    count[0] > MAX_ITEMS
                    or not isinstance(n, dict)
                    or set(n) != {"id", "label", "children"}
                ):
                    raise ValueError("invalid tree node")
                ident = _text(n["id"])
                label = _text(n["label"])
                if not ident or ident in seen or not isinstance(n["children"], list):
                    raise ValueError("invalid tree node")
                seen.add(ident)
                out.append(
                    {
                        "id": ident,
                        "label": label,
                        "children": nodes(n["children"], depth + 1),
                    }
                )
            return out

        return {
            "type": kind,
            "revision": model["revision"],
            "nodes": nodes(model["nodes"], 1),
        }
    if kind == "menu":
        if (
            set(model) != {"type", "revision", "items"}
            or not isinstance(model["items"], list)
            or len(model["items"]) > MAX_ITEMS
        ):
            raise ValueError("invalid menu")
        out = []
        seen = set()
        for item in model["items"]:
            if not isinstance(item, dict) or set(item) != {"id", "label", "enabled"}:
                raise ValueError("invalid menu item")
            ident = _text(item["id"])
            if not ident or ident in seen or type(item["enabled"]) is not bool:
                raise ValueError("invalid menu item")
            seen.add(ident)
            out.append(
                {"id": ident, "label": _text(item["label"]), "enabled": item["enabled"]}
            )
        return {"type": kind, "revision": model["revision"], "items": out}
    if kind == "document":
        if (
            set(model) != {"type", "revision", "paragraphs"}
            or not isinstance(model["paragraphs"], list)
            or len(model["paragraphs"]) > MAX_ITEMS
        ):
            raise ValueError("invalid document")
        paragraphs = []
        total = 0
        for p in model["paragraphs"]:
            if not isinstance(p, list) or len(p) > MAX_ITEMS:
                raise ValueError("invalid paragraph")
            total += len(p)
            if total > 2048:
                raise ValueError("document too large")
            runs = []
            for r in p:
                if (
                    not isinstance(r, dict)
                    or set(r) - {"text", "bold", "italic"}
                    or "text" not in r
                ):
                    raise ValueError("invalid run")
                if any(type(r.get(k, False)) is not bool for k in ("bold", "italic")):
                    raise ValueError("invalid style")
                runs.append(
                    {
                        "text": _text(r["text"]),
                        "bold": r.get("bold", False),
                        "italic": r.get("italic", False),
                    }
                )
            paragraphs.append(runs)
        return {"type": kind, "revision": model["revision"], "paragraphs": paragraphs}
    raise ValueError("unsupported model type")


def render_model(model, toolkit, dispatch=None, *, gtk_tree_ids=False):
    """Render validated data using GTK4 (``gtk``) or PyQt5 (``qt``).

    Menu dispatch receives ``(model_revision, item_id)``; only item IDs are
    dispatched, never callback names supplied by model data.
    Read-only Qt tree items carry the model-local node ID in column zero's
    Qt.UserRole. GTK trees keep one label column by default. Pass
    gtk_tree_ids=True only for GTK trees to add the node ID as an undisplayed
    second TreeStore column. Mutable metadata does not authorize an operation.
    """
    m = validate_model(model)
    if toolkit not in ("gtk", "qt"):
        raise ValueError("toolkit must be gtk or qt")
    if type(gtk_tree_ids) is not bool or (
        gtk_tree_ids and (toolkit != "gtk" or m["type"] != "tree")
    ):
        raise ValueError("gtk_tree_ids requires a boolean and is enabled only for GTK trees")
    if m["type"] == "menu" and dispatch is not None and not callable(dispatch):
        raise ValueError("dispatch must be callable")
    if toolkit == "gtk":
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        Gtk.init()
        if m["type"] == "table":
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for values in [m["columns"]] + m["rows"]:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
                for value in values:
                    row.append(Gtk.Label(label=value))
                box.append(row)
            return box
        if m["type"] == "tree":

            def build(items):
                store = Gtk.TreeStore(str, str) if gtk_tree_ids else Gtk.TreeStore(str)

                def add(nodes, parent=None):
                    for n in nodes:
                        values = [n["label"], n["id"]] if gtk_tree_ids else [n["label"]]
                        it = store.append(parent, values)
                        add(n["children"], it)

                add(items)
                view = Gtk.TreeView(model=store)
                view.append_column(
                    Gtk.TreeViewColumn("", Gtk.CellRendererText(), text=0)
                )
                return view

            return build(m["nodes"])
        if m["type"] == "menu":
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for item in m["items"]:
                b = Gtk.Button(label=item["label"])
                b.set_sensitive(item["enabled"])
                if dispatch and item["enabled"]:
                    b.connect(
                        "clicked", lambda _b, i=item: dispatch(m["revision"], i["id"])
                    )
                box.append(b)
            return box
        from gi.repository import Pango

        view = Gtk.TextView(editable=False)
        buf = view.get_buffer()
        tags = {
            (b, i): buf.create_tag(
                None,
                weight=Pango.Weight.BOLD if b else Pango.Weight.NORMAL,
                style=Pango.Style.ITALIC if i else Pango.Style.NORMAL,
            )
            for b in (False, True)
            for i in (False, True)
        }
        for index, para in enumerate(m["paragraphs"]):
            if index:
                buf.insert(buf.get_end_iter(), "\n")
            for run in para:
                buf.insert_with_tags(
                    buf.get_end_iter(), run["text"], tags[run["bold"], run["italic"]]
                )
        return view
    from PyQt5 import QtWidgets, QtGui

    if QtWidgets.QApplication.instance() is None:
        global _qt_app
        _qt_app = QtWidgets.QApplication([])
    if m["type"] == "table":
        w = QtWidgets.QTableWidget(len(m["rows"]), len(m["columns"]))
        w.setHorizontalHeaderLabels(m["columns"])
        w.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        for y, row in enumerate(m["rows"]):
            for x, value in enumerate(row):
                w.setItem(y, x, QtWidgets.QTableWidgetItem(value))
        return w
    if m["type"] == "tree":
        from PyQt5.QtCore import Qt

        w = QtWidgets.QTreeWidget()
        w.setHeaderHidden(True)

        def add(parent, ns):
            for n in ns:
                it = QtWidgets.QTreeWidgetItem([n["label"]])
                it.setData(0, Qt.UserRole, n["id"])
                (parent.addChild(it) if parent else w.addTopLevelItem(it))
                add(it, n["children"])

        add(None, m["nodes"])
        return w
    if m["type"] == "menu":
        w = QtWidgets.QMenu()
        for item in m["items"]:
            a = w.addAction(item["label"])
            a.setEnabled(item["enabled"])
            if dispatch and item["enabled"]:
                a.triggered.connect(
                    lambda _checked=False, i=item: dispatch(m["revision"], i["id"])
                )
        return w
    w = QtWidgets.QTextEdit()
    w.setReadOnly(True)
    cursor = w.textCursor()
    for pi, para in enumerate(m["paragraphs"]):
        if pi:
            cursor.insertBlock()
        for r in para:
            fmt = QtGui.QTextCharFormat()
            fmt.setFontWeight(QtGui.QFont.Bold if r["bold"] else QtGui.QFont.Normal)
            fmt.setFontItalic(r["italic"])
            cursor.insertText(r["text"], fmt)
    w.setTextCursor(cursor)
    return w
