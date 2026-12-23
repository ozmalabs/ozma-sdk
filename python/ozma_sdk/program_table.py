"""Native, read-only-by-default table controls for GTK4 and Qt5."""

from copy import deepcopy

from .widget_models import validate_model


class NativeTable:
    def __init__(self, toolkit, model, *, commit=None):
        if toolkit not in ("gtk4", "qt5"):
            raise ValueError("toolkit must be gtk4 or qt5")
        self.toolkit = toolkit
        self._model = validate_model(model)
        if self._model["type"] != "table":
            raise ValueError("expected table model")
        if commit is not None and not callable(commit):
            raise ValueError("commit must be callable")
        self._commit = commit
        self._generation = 0
        self._busy = False
        self._filter = ""
        self._sort_column = None
        self._descending = False
        self._qt_app = None
        self._gtk = None
        self._qt = None
        if toolkit == "qt5":
            from PyQt5 import QtWidgets

            self._qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
                []
            )
            self.root = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(self.root)
            self.filter_field = QtWidgets.QLineEdit()
            self.filter_field.setPlaceholderText("Filter rows")
            layout.addWidget(self.filter_field)
            self.table = QtWidgets.QTableWidget()
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
            layout.addWidget(self.table)
            self.filter_field.textChanged.connect(self.set_filter)
            self.table.horizontalHeader().sectionClicked.connect(
                lambda c: self.sort(c, self._sort_column == c and not self._descending)
            )
        else:
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk

            Gtk.init()
            self._gtk = Gtk
            self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self.filter_field = Gtk.Entry(placeholder_text="Filter rows")
            self.filter_field.connect(
                "changed", lambda e: self.set_filter(e.get_text())
            )
            self.root.append(self.filter_field)
            self.table = Gtk.Grid(column_spacing=4, row_spacing=2)
            self.root.append(self.table)
        self._render()

    @property
    def rows(self):
        indices = [
            i
            for i, row in enumerate(self._model["rows"])
            if self._filter.casefold() in " ".join(row).casefold()
        ]
        if self._sort_column is not None:
            indices.sort(
                key=lambda i: self._model["rows"][i][self._sort_column].casefold(),
                reverse=self._descending,
            )
        return indices

    def set_filter(self, text):
        self._filter = str(text)
        self._render()

    def sort(self, column, descending=False):
        if not 0 <= int(column) < len(self._model["columns"]):
            raise IndexError("invalid column")
        self._sort_column, self._descending = int(column), bool(descending)
        self._render()

    def edit(self, display_row, column, value):
        if self._commit is None or self._busy:
            return False
        visible = self.rows
        if type(display_row) is not int or not 0 <= display_row < len(visible):
            raise IndexError("invalid display row")
        if type(column) is not int or not 0 <= column < len(self._model["columns"]):
            raise IndexError("invalid column")
        original = visible[display_row]
        proposal = {
            "revision": self._model["revision"],
            "op": "cell",
            "row": original,
            "column": column,
            "before": self._model["rows"][original][column],
            "value": value,
        }
        if type(value) != str or len(value) > 4096 or "\0" in value:
            return False
        self._busy = True
        try:
            accepted = self._commit(deepcopy(proposal))
        finally:
            self._busy = False
        if accepted is False:
            return False
        updated = validate_model(accepted)
        from .widget_edit import propose_edit

        if updated != propose_edit(self._model, proposal, lambda _: True):
            raise ValueError("unexpected edit result")
        if (
            updated["type"] != "table"
            or updated["revision"] != self._model["revision"] + 1
            or updated["columns"] != self._model["columns"]
        ):
            raise ValueError("commit must return a newer validated table model")
        self._model = updated
        self._render()
        return True

    def _render(self):
        self._generation += 1
        generation = self._generation

        def submit(widget, y, x, value):
            if generation != self._generation:
                return
            try:
                if not self.edit(y, x, value):
                    self._render()
            except (ValueError, PermissionError):
                self._render()

        columns, data = self._model["columns"], self._model["rows"]
        indices = self.rows
        if self.toolkit == "qt5":
            from PyQt5 import QtWidgets

            self.table.clearContents()
            self.table.setRowCount(len(indices))
            self.table.setColumnCount(len(columns))
            self.table.setHorizontalHeaderLabels(columns)
            for y, original in enumerate(indices):
                for x, text in enumerate(data[original]):
                    if self._commit and "\n" not in text:
                        entry = QtWidgets.QLineEdit(text)
                        entry.setAccessibleName(f"{columns[x]} row {original + 1}")
                        entry.returnPressed.connect(
                            lambda e=entry, r=y, c=x: submit(e, r, c, e.text())
                        )
                        self.table.setCellWidget(y, x, entry)
                        continue
                    item = QtWidgets.QTableWidgetItem(text)
                    item.setData(32, original)
                    self.table.setItem(y, x, item)
                    item.setData(
                        QtWidgets.Qt.AccessibleTextRole
                        if hasattr(QtWidgets, "Qt")
                        else 11,
                        text,
                    )
            return
        Gtk = self._gtk
        child = self.table.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.table.remove(child)
            child = nxt
        for x, title in enumerate(columns):
            button = Gtk.Button(label=title)
            button.connect(
                "clicked",
                lambda _b, c=x: self.sort(
                    c, self._sort_column == c and not self._descending
                ),
            )
            self.table.attach(button, x, 0, 1, 1)
        for y, original in enumerate(indices, 1):
            for x, text in enumerate(data[original]):
                if self._commit and "\n" not in text:
                    entry = Gtk.Entry(text=text)
                    entry.update_property(
                        [Gtk.AccessibleProperty.LABEL],
                        [f"{columns[x]} row {original + 1}"],
                    )
                    entry.connect(
                        "activate",
                        lambda e, r=y - 1, c=x: submit(e, r, c, e.get_text()),
                    )
                    self.table.attach(entry, x, y, 1, 1)
                    continue
                label = Gtk.Label(label=text)
                label.set_selectable(True)
                label.set_tooltip_text(text)
                label.set_accessible_role(Gtk.AccessibleRole.CELL)
                self.table.attach(label, x, y, 1, 1)
