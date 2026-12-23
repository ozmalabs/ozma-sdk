"""Connect persisted program selections to browser and native controls."""

from .program_selection import SelectionStore
from .widget_models import validate_model


class SelectionHandoff:
    """Bridge a visible model's selection to a browser or NativeEditor."""

    def __init__(self, store, session, records, key, model):
        from .program_selection_sync import RemoteSelectionStore

        if not isinstance(store, (SelectionStore, RemoteSelectionStore)):
            raise ValueError("store must be a SelectionStore")
        self.store = store
        self.session = session
        self.records = records
        self.key = key
        self.model = validate_model(model)
        self.generation = 0
        self.active = True
        self._selection = store.load(session, records, key, model)

    def _receive(self, selection, revision=None):
        if not self.active or (
            revision is not None and revision != self.model.get("revision")
        ):
            return False
        try:
            self.store.save(self.session, self.records, self.key, self.model, selection)
        except (ValueError, OSError, TypeError):
            return False
        self._selection = dict(selection)
        return True

    def browser_options(self):
        generation = self.generation

        def receive(request):
            app = self.records["application"]
            if (
                generation != self.generation
                or type(request) != dict
                or request.get("appId") != app["app_id"]
                or request.get("revision") != app["revision"]
                or request.get("model") != self.key
                or type(request.get("modelRevision")) != int
            ):
                return False
            return self._receive(request.get("selection"), request["modelRevision"])

        return {
            "selections": {self.key: dict(self._selection)}
            if self._selection is not None
            else {},
            "onSelection": receive,
        }

    def attach(self, editor):
        """Wire field focus to selection persistence and restoration."""
        if not hasattr(editor, "fields"):
            raise ValueError("editor must expose NativeEditor.fields")
        if editor.model != self.model:
            raise ValueError("stale model")
        self.active = True
        self.generation += 1
        generation = self.generation
        # Field focus is the portable native signal; map it to model coordinates.
        for coordinate, field in editor.fields.items():

            def selected(*_args, coordinate=coordinate, widget=field):
                if (
                    self.active
                    and self.generation == generation
                    and editor.fields.get(coordinate) is widget
                    and editor.model == self.model
                ):
                    value = (
                        {"id": coordinate[0]}
                        if len(coordinate) == 1
                        else {"paragraph": coordinate[0], "run": coordinate[1]}
                    )
                    self._receive(value, editor.model.get("revision"))

            if editor.toolkit == "gtk4":
                from gi.repository import Gtk

                focus = Gtk.EventControllerFocus()
                focus.connect("enter", selected)
                field.add_controller(focus)
            else:
                _SelectionFocusFilter(field, selected)
            if self._selection:
                current = (
                    {"id": coordinate[0]}
                    if len(coordinate) == 1
                    else {"paragraph": coordinate[0], "run": coordinate[1]}
                )
                if current == self._selection:
                    if editor.toolkit == "gtk4":
                        field.grab_focus()
                    else:
                        field.setFocus()
        return self

    def detach(self):
        self.active = False
        self.generation += 1


class _SelectionFocusFilter:
    def __init__(self, parent, callback):
        from PyQt5 import QtCore

        self._filter = type(
            "FocusFilter",
            (QtCore.QObject,),
            {
                "eventFilter": lambda obj, watched, event: (
                    (callback() if event.type() == 8 else None) or False
                )
            },
        )(parent)
        parent.installEventFilter(self._filter)
