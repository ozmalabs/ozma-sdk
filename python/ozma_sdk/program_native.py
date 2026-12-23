"""Native, intent-planned program command bars for GTK4 and Qt5."""

from copy import deepcopy


class ProgramBar:
    """Render planned widget intents using native toolkit controls.

    Controls start disabled unless a policy explicitly enables them. Each
    activation requires affirmative authorization and, when requested,
    affirmative confirmation from the host callbacks.
    """

    def __init__(
        self,
        toolkit,
        records,
        *,
        dispatch=None,
        authorize=None,
        confirm=None,
        rules=None,
        state=None,
        preference="native",
        on_layout=None,
        working_area=None,
    ):
        if toolkit not in ("gtk4", "qt5"):
            raise ValueError("toolkit must be 'gtk4' or 'qt5'")
        self.toolkit = toolkit
        self.records = deepcopy(records)
        self.dispatch = dispatch
        self.authorize = authorize
        self.confirm = confirm
        self.rules = deepcopy(rules)
        self._busy = False
        self.state = deepcopy(state)
        self._generation = 0
        self.working_area = working_area
        self.search = None
        self._search_text = ""
        self.buttons = {}
        self._load_toolkit()
        self.root = self._make_root()
        self.on_layout = None
        self.set_layout(preference)
        self.on_layout = on_layout

    def _load_toolkit(self):
        if self.toolkit == "gtk4":
            import gi

            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk

            self._gtk = Gtk
        else:
            from PyQt5 import QtWidgets

            self._qt = QtWidgets

    def _make_root(self):
        return (
            self._gtk.Box(orientation=self._gtk.Orientation.VERTICAL)
            if self.toolkit == "gtk4"
            else self._qt.QWidget()
        )

    def set_state(self, state):
        self.state = deepcopy(state)
        self.set_layout(self.layout)

    def set_layout(self, layout):
        if layout not in ("native", "office", "docs"):
            raise ValueError("unsupported layout")
        from .program_intent import plan

        previous = getattr(self, "layout", None)
        self.layout = layout
        self._generation += 1
        generation = self._generation
        self.buttons = {}
        groups = plan(self.records, rules=self.rules, state=self.state)
        nodes = self.records["intent"]["extensions"]["org.ozma.widget-import/1"][
            "nodes"
        ]
        labels = {n["id"]: n["label"] for n in nodes}
        for group in groups:
            for item in group["items"]:
                item["label"] = labels[item["id"]]
                item["enabled"] = (
                    item["enabled"]
                    and callable(self.dispatch)
                    and callable(self.authorize)
                )
        self._planned_groups = groups
        if self.toolkit == "gtk4":
            self._render_gtk(groups, generation)
        else:
            self._render_qt(groups, generation)
        self._filter(self._search_text)
        if previous != layout and self.on_layout:
            self.on_layout(layout)
        return self.root

    def _activate(self, item, generation):
        if generation != self._generation or item.get("enabled") is not True:
            return False
        control = next(
            (
                c
                for c in self.records["intent"].get("controls", [])
                if c["id"] == item["id"]
            ),
            None,
        )
        if control is None:
            return False
        task = self.records["application"].get("tasks", {}).get(control["target"], {})
        request = {
            "appId": self.records["application"]["app_id"],
            "revision": self.records["application"]["revision"],
            "control": control["id"],
            "target": control["target"],
            "task": deepcopy(task),
            "arguments": {},
        }
        if self._busy:
            return False
        self._busy = True
        try:
            if task["confirmation"] and (
                not self.confirm or self.confirm(deepcopy(request)) is not True
            ):
                return False
            if (
                generation != self._generation
                or self.authorize(deepcopy(request)) is not True
            ):
                return False
            if generation != self._generation:
                return False
            return self.dispatch(request) is True
        finally:
            self._busy = False

    def _render_gtk(self, groups, generation):
        Gtk = self._gtk
        while child := self.root.get_first_child():
            self.root.remove(child)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search commands")
        search.set_text(self._search_text)
        search.connect(
            "changed",
            lambda entry: (
                self._filter(entry.get_text())
                if generation == self._generation
                else None
            ),
        )
        search.connect("activate", lambda entry: self._submit_search(generation))
        self.root.append(search)
        self.search = search
        if hasattr(self, "_shortcuts"):
            self.root.remove_controller(self._shortcuts)
        shortcuts = self._shortcuts = Gtk.ShortcutController()
        self.root.add_controller(shortcuts)
        if self.layout == "office":
            tabs = Gtk.Notebook()
            self.root.append(tabs)
        elif self.layout == "docs":
            menus = Gtk.Box(spacing=4)
            self.root.append(menus)
        for group in groups:
            box = Gtk.Box(spacing=4)
            if self.layout == "office":
                tabs.append_page(box, Gtk.Label(label=group["label"]))
            elif self.layout == "docs":
                box.set_orientation(Gtk.Orientation.VERTICAL)
                pop = Gtk.Popover()
                pop.set_child(box)
                menu = Gtk.MenuButton(label=group["label"])
                menu.set_popover(pop)
                menus.append(menu)
            else:
                box.append(Gtk.Label(label=group["label"]))
                self.root.append(box)
            for item in group["items"]:
                label = item["label"]
                if item.get("shortcut"):
                    label += f"  ({item['shortcut']})"
                button = Gtk.Button(label=label)
                button.set_sensitive(item["enabled"])
                if item["primary"]:
                    button.add_css_class("suggested-action")
                button.connect(
                    "clicked", lambda _, i=item: self._activate(i, generation)
                )
                box.append(button)
                self.buttons[item["id"]] = button
                if item.get("shortcut"):
                    trigger = Gtk.ShortcutTrigger.parse_string(
                        f"<Alt><Shift>{item['shortcut']}"
                    )
                    action = Gtk.CallbackAction.new(
                        lambda *_args, i=item: self._activate(i, generation)
                    )
                    shortcuts.add_shortcut(Gtk.Shortcut.new(trigger, action))
        if self.working_area is not None:
            self.root.append(self.working_area)

    def _render_qt(self, groups, generation):
        Qt = self._qt
        outer = self.root.layout() or Qt.QVBoxLayout(self.root)
        while outer.count():
            old = outer.takeAt(0).widget()
            if old is self.working_area:
                continue
            old.hide()
            old.deleteLater()
        search = Qt.QLineEdit()
        search.setPlaceholderText("Search commands")
        search.setText(self._search_text)
        search.textChanged.connect(
            lambda text: self._filter(text) if generation == self._generation else None
        )
        search.returnPressed.connect(lambda: self._submit_search(generation))
        outer.addWidget(search)
        self.search = search
        if self.layout == "office":
            tabs = Qt.QTabWidget()
            outer.addWidget(tabs)
        elif self.layout == "docs":
            menus = Qt.QMenuBar()
            outer.addWidget(menus)
        for group in groups:
            if self.layout == "docs":
                menu = menus.addMenu(group["label"].replace("&", "&&"))
            else:
                box = Qt.QWidget()
                row = Qt.QHBoxLayout(box)
                if self.layout == "office":
                    tabs.addTab(box, group["label"].replace("&", "&&"))
                else:
                    title = Qt.QLabel()
                    title.setTextFormat(0)
                    title.setText(group["label"])
                    row.addWidget(title)
                    outer.addWidget(box)
            for item in group["items"]:
                label = item["label"].replace("&", "&&")
                if self.layout == "docs":
                    button = menu.addAction(label)
                    signal = button.triggered
                    if item.get("shortcut"):
                        button.setShortcut(f"Alt+Shift+{item['shortcut']}")
                    if item["primary"]:
                        menu.setDefaultAction(button)
                else:
                    button = Qt.QPushButton(label)
                    if item.get("shortcut"):
                        button.setShortcut(f"Alt+Shift+{item['shortcut']}")
                    row.addWidget(button)
                    signal = button.clicked
                    if item["primary"]:
                        button.setStyleSheet("font-weight:bold")
                button.setEnabled(item["enabled"])
                signal.connect(
                    lambda checked=False, i=item: self._activate(i, generation)
                )
                self.buttons[item["id"]] = button

        if self.working_area is not None:
            outer.addWidget(self.working_area)

    def _submit_search(self, generation):
        query = self._search_text.casefold().strip()
        matches = [
            item
            for group in self._planned_groups
            for item in group["items"]
            if query and query in item["label"].casefold()
        ]
        if len(matches) == 1:
            return self._activate(matches[0], generation)
        return False

    def _filter(self, text):
        self._search_text = text
        query = text.casefold().strip()
        for key, button in self.buttons.items():
            item = next(
                (i for g in self._planned_groups for i in g["items"] if i["id"] == key),
                None,
            )
            if item is not None:
                visible = not query or query in item["label"].casefold()
                if self.toolkit == "gtk4":
                    button.set_visible(visible)
                else:
                    button.setVisible(visible)
