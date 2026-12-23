"""Explicit, version-bound edit proposals for bounded widget models."""

from copy import deepcopy

from .delta_difference import difference, apply_difference
from .widget_models import validate_model


def propose_edit(model, proposal, authorize):
    """Authorize and apply one supported edit, returning a detached model.

    ``authorize`` is called with a detached proposal containing its source
    revision and reversible delta. It must return True to apply the edit.
    """
    if not callable(authorize):
        raise ValueError("authorize must be callable")
    base = validate_model(model)
    if not isinstance(proposal, dict) or set(proposal) - {
        "revision",
        "op",
        "row",
        "column",
        "before",
        "value",
        "id",
        "parent_id",
        "paragraph",
        "run",
        "start",
        "end",
        "bold",
        "italic",
    }:
        raise ValueError("invalid proposal")
    if (
        type(proposal.get("revision")) is not int
        or proposal["revision"] != base["revision"]
    ):
        raise ValueError("stale proposal")
    p = deepcopy(proposal)
    kind, op = base["type"], p.get("op")
    fields = {
        "cell": {"row", "column", "before", "value"},
        "rename": {"id", "before", "value"},
        "move": {"id", "before", "parent_id"},
        "replace_run": {"paragraph", "run", "before", "value"},
        "insert_paragraph": {"paragraph", "value"},
        "format_range": {"start", "end", "bold", "italic"},
    }
    if (
        not isinstance(op, str)
        or op not in fields
        or set(p) != fields[op] | {"revision", "op"}
    ):
        raise ValueError("invalid edit fields")
    if kind == "table" and op == "cell":
        r, c = p.get("row"), p.get("column")
        if (
            type(r) is not int
            or type(c) is not int
            or not 0 <= r < len(base["rows"])
            or not 0 <= c < len(base["columns"])
        ):
            raise ValueError("invalid cell index")
        if type(p.get("before")) is not str or base["rows"][r][c] != p["before"]:
            raise ValueError("stale cell value")
        base["rows"][r][c] = p.get("value")
    elif kind == "tree" and op in ("rename", "move"):
        found = {}
        parents = {}

        def walk(items, parent=None):
            for n in items:
                found[n["id"]] = n
                parents[n["id"]] = (items, parent)
                walk(n["children"], n["id"])

        walk(base["nodes"])
        ident = p.get("id")
        if not isinstance(ident, str) or ident not in found:
            raise ValueError("unknown tree node")
        node = found[ident]
        if op == "rename":
            if type(p.get("before")) is not str or node["label"] != p["before"]:
                raise ValueError("stale tree label")
            node["label"] = p.get("value")
        else:
            parent_id = p.get("parent_id")
            if p["before"] != parents[ident][1]:
                raise ValueError("stale tree parent")
            if parent_id is not None and (
                not isinstance(parent_id, str) or parent_id not in found
            ):
                raise ValueError("unknown parent")
            cursor = parent_id
            while cursor is not None:
                if cursor == ident:
                    raise ValueError("tree move cycle")
                cursor = parents[cursor][1]
            source, _ = parents[ident]
            source.remove(node)
            (
                base["nodes"] if parent_id is None else found[parent_id]["children"]
            ).append(node)
    elif kind == "document" and op == "format_range":
        start, end = p.get("start"), p.get("end")
        text = "\n".join(
            "".join(run["text"] for run in para) for para in base["paragraphs"]
        )
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(text)
            or type(p.get("bold")) is not bool
            or type(p.get("italic")) is not bool
        ):
            raise ValueError("invalid document range")
        cursor = 0
        paragraphs = []
        for pi, para in enumerate(base["paragraphs"]):
            rebuilt = []
            for run in para:
                a, b = cursor, cursor + len(run["text"])
                if b <= start or a >= end or a == b:
                    rebuilt.append(run)
                    cursor = b
                    continue
                cuts = sorted({0, b - a, max(0, start - a), min(b - a, end - a)})
                for lo, hi in zip(cuts, cuts[1:]):
                    if lo == hi:
                        continue
                    piece = dict(run, text=run["text"][lo:hi])
                    if a + lo < end and a + hi > start:
                        piece.update(bold=p["bold"], italic=p["italic"])
                    rebuilt.append(piece)
                cursor = b
            paragraphs.append(rebuilt)
            if pi + 1 < len(base["paragraphs"]):
                cursor += 1
        base["paragraphs"] = paragraphs
    elif kind == "document" and op in ("replace_run", "insert_paragraph"):
        if op == "replace_run":
            pi, ri = p.get("paragraph"), p.get("run")
            if (
                type(pi) is not int
                or type(ri) is not int
                or not 0 <= pi < len(base["paragraphs"])
                or not 0 <= ri < len(base["paragraphs"][pi])
            ):
                raise ValueError("invalid run index")
            if (
                not isinstance(p.get("before"), dict)
                or base["paragraphs"][pi][ri] != p["before"]
            ):
                raise ValueError("stale run")
            base["paragraphs"][pi][ri] = p.get("value")
        else:
            index = p.get("paragraph")
            if type(index) is not int or not 0 <= index <= len(base["paragraphs"]):
                raise ValueError("invalid paragraph index")
            if not isinstance(p.get("value"), list):
                raise ValueError("paragraph must be a run list")
            base["paragraphs"].insert(index, p["value"])
    else:
        raise ValueError("unsupported edit")
    base["revision"] += 1
    after = validate_model(base)
    edits = difference(validate_model(model), after)
    request = {"revision": model["revision"], "op": op, "delta": deepcopy(edits)}
    if authorize(request) is not True:
        raise PermissionError("edit not authorized")
    result = apply_difference(validate_model(model), edits)
    return validate_model(result)


def editable_table(model, toolkit, emit):
    """Create an editable native table; emit a proposal only on explicit commit."""
    base = validate_model(model)
    if base["type"] != "table" or not callable(emit):
        raise ValueError("expected table model and callback")
    if toolkit == "qt":
        from PyQt5 import QtWidgets

        if QtWidgets.QApplication.instance() is None:
            global _qt_app
            _qt_app = QtWidgets.QApplication([])
        w = QtWidgets.QTableWidget(len(base["rows"]), len(base["columns"]))
        w.setHorizontalHeaderLabels(base["columns"])
        for r, row in enumerate(base["rows"]):
            for c, value in enumerate(row):
                w.setItem(r, c, QtWidgets.QTableWidgetItem(value))

        def commit():
            item = w.currentItem()
            if item is not None:
                r, c = item.row(), item.column()
                emit(
                    {
                        "revision": base["revision"],
                        "op": "cell",
                        "row": r,
                        "column": c,
                        "before": base["rows"][r][c],
                        "value": item.text(),
                    }
                )

        w.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
        )
        from PyQt5 import QtGui

        shortcut = QtWidgets.QShortcut(QtGui.QKeySequence("Ctrl+Return"), w)
        shortcut.activated.connect(commit)
        w.commit_edit = commit
        return w
    if toolkit == "gtk":
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        Gtk.init()
        grid = Gtk.Grid()
        for c, text in enumerate(base["columns"]):
            grid.attach(Gtk.Label(label=text), c, 0, 1, 1)
        entries = []
        for r, row in enumerate(base["rows"]):
            for c, value in enumerate(row):
                entry = Gtk.Entry(text=value)
                grid.attach(entry, c, r + 1, 1, 1)
                entries.append((entry, r, c, value))
                button = Gtk.Button(label="Commit")
                button.connect(
                    "clicked",
                    lambda _b, e=entry, y=r, x=c, old=value: emit(
                        {
                            "revision": base["revision"],
                            "op": "cell",
                            "row": y,
                            "column": x,
                            "before": old,
                            "value": e.get_text(),
                        }
                    ),
                )
                grid.attach(button, c, len(base["rows"]) + r + 1, 1, 1)
        grid.entries = entries
        return grid
    raise ValueError("toolkit must be gtk or qt")
