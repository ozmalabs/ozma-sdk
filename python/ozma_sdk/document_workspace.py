"""Python adapter for the DOM-free document workspace state machine."""

import json
from pathlib import Path


def surface_selector(workspace, select):
    """Emit stable IDs from a filtered plan. Only a new owner plan changes selection."""
    from .delivery_intent import COMPOSITION
    from .command_bar import Gtk

    intent = workspace["intent"]
    application = workspace["application"]
    binding = intent["extensions"][COMPOSITION]
    members = workspace["surfaces"]
    ids = {s["id"] for s in members}
    if (
        binding != {"selection": "local-exclusive", "control": "switch-surface"}
        or intent["rules"]
        or application["app_id"] != workspace["id"]
        or application["revision"] != intent["application"]["revision"]
        or application["tasks"]["select"]["operation"] != "select"
        or not any(
            c["id"] == binding["control"] and c["target"] == "select"
            for c in intent["controls"]
        )
        or len(ids) != len(members)
        or workspace["selected"] not in ids
    ):
        raise ValueError("Unsupported surface selector")
    root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    buttons = {}
    for member in members:
        key = member["id"]
        button = Gtk.Button(label=member["title"])
        button.set_sensitive(key != workspace["selected"])
        button.connect("clicked", lambda _, target=key: select(target))
        root.append(button)
        buttons[key] = button
    return root, buttons


class Workspace:
    """Run the trusted workspace state machine in JavaScriptCore."""

    def __init__(self):
        import gi

        gi.require_version("JavaScriptCore", "6.0")
        from gi.repository import JavaScriptCore

        self._javascript_core = JavaScriptCore
        self._context = JavaScriptCore.Context.new()
        source_path = Path(__file__).with_name("delivery_assets") / "workspace.js"
        source = source_path.read_text(encoding="utf-8")
        self._context.evaluate(source, -1)
        exception = self._context.get_exception()
        if exception:
            self._context.clear_exception()
            raise ValueError(str(exception))

    def dispatch(self, event):
        """Dispatch a JSON-compatible event and return the resulting snapshot."""
        encoded = json.dumps(event, allow_nan=False)
        value = self._javascript_core.Value.new_from_json(self._context, encoded)
        machine = self._context.get_value("ozmaWorkspace")
        result = machine.function_call([value])
        exception = self._context.get_exception()
        if exception:
            self._context.clear_exception()
            raise ValueError(str(exception))
        if result is None:
            raise ValueError("workspace state machine returned no value")
        try:
            snapshot = json.loads(result.to_json(0))
        except (TypeError, ValueError) as error:
            raise ValueError("workspace returned invalid JSON") from error
        return snapshot


class DocumentHeader:
    """GTK4 document picker and status header."""

    def __init__(self, workspace, changed, app):
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
        from .delivery_intent import WORKSPACE, verify

        verify(app)
        config = app["intent"].get("extensions", {}).get(WORKSPACE)
        if not config:
            raise ValueError("Document workspace profile required")

        self.workspace = workspace
        self.changed = changed
        self._refreshing = False
        self._documents = []
        self.root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.picker = Gtk.DropDown.new_from_strings([])
        self.picker.update_property([Gtk.AccessibleProperty.LABEL], [config["label"]])
        self.status = Gtk.Label(label="")
        self.root.append(self.picker)
        self.root.append(self.status)
        self.picker.connect("notify::selected", self._on_selected)

    def refresh(self, snapshot):
        self._refreshing = True
        try:
            if self._documents != snapshot["documents"]:
                self._documents = list(snapshot["documents"])
                self.picker.set_model(
                    self._string_model([d["name"] for d in self._documents])
                )
            self.picker.set_sensitive(bool(self._documents))
            selected_id = snapshot.get("selected")
            selected_index = next(
                (
                    index
                    for index, document in enumerate(self._documents)
                    if document.get("id") == selected_id
                ),
                0 if self._documents else 0xFFFFFFFF,
            )
            self.picker.set_selected(selected_index)
            self.status.set_text(str(snapshot.get("status", "")))
        finally:
            self._refreshing = False

    @staticmethod
    def _string_model(names):
        from gi.repository import Gtk

        return Gtk.StringList.new(names)

    def _on_selected(self, picker, _property):
        if self._refreshing:
            return
        index = picker.get_selected()
        if index >= len(self._documents):
            return
        snapshot = self.workspace.dispatch(
            {"type": "select", "id": self._documents[index]["id"]}
        )
        self.refresh(snapshot)
        self.changed(snapshot)


def linked_values(plan, acknowledge=None, control=None):
    """Render only transient, owner-filtered readings; never request source state."""
    from .delivery_intent import CELL_VIEW
    from .command_bar import Gtk

    policy = plan["workspace"]["intent"]["extensions"].get(CELL_VIEW)
    expected = {
        "when": "open",
        "access": "read",
        "storage": "transient",
        "missing": "unavailable",
    }
    if policy and policy.get("when") == "visible":
        interval = policy.get("intervalMs")
        if type(interval) is not int or not 5000 <= interval <= 300000:
            raise ValueError("Unsupported refresh interval")
        expected.update(when="visible", intervalMs=interval, onFailure="clear")
    if (
        policy
        and policy.get("notifyOnSave") == "same-origin"
        and expected["when"] == "visible"
    ):
        expected["notifyOnSave"] = "same-origin"
    if (
        policy
        and policy.get("watchReadings") == "prefer-owner"
        and expected["when"] == "visible"
    ):
        expected["watchReadings"] = "prefer-owner"
    if policy != expected:
        raise ValueError("Unsupported linked value policy")
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    for reading in plan.get("readings", []):
        text = reading["value"] if reading["value"] is not None else "Unavailable"
        if reading.get("type") == "money" and reading["value"] is not None:
            text = f"{reading['measure']['currency']} {text} · {reading['measure']['period']}"
        elif reading.get("type") == "quantity" and reading["value"] is not None:
            if reading["measure"].get("statistic") == "sustained-outside":
                text = (
                    "Sustained"
                    if text is True
                    else "Not sustained"
                    if text is False
                    else "Unavailable"
                )
            elif reading["measure"].get("statistic") == "outside-count":
                text = f"{text} {'sample' if text == '1' else 'samples'}"
            else:
                text = f"{text} {reading['measure']['unit']}"
        prefix = f"{reading['label']}: "
        suffix = f" · {'Remote' if reading.get('provider') == 'remote' else 'At open'} · v{reading['version']}"
        label = Gtk.Label(label=prefix + str(text) + suffix, wrap=True)
        root.append(label)
        incident = reading.get("incident")
        if incident:
            for job in filter(None,[incident.get('job'),*incident.get('retainedJobs',[])]):
                job_id=job.get('id',incident['id'])
                if job.get('receipt'):
                    root.append(Gtk.Label(label=('Cancelled by ' if job['receipt']['status']=='cancelled' else 'Accepted by ')+job['receipt']['provider']))
                if control and job.get('canControl') and job['state'] in ('pending','suspended'):
                    feedback=Gtk.Label()
                    for action in ('suspend' if job['state']=='pending' else 'resume','cancel'):
                        payload=dict(principal=plan['principal'],workspace=plan['workspace']['id'],pin=plan['pin'],binding=reading['id'],id=job_id,revision=job['revision'],action=action)
                        button=Gtk.Button(label=action.title()+' job')
                        def change(button,body=payload,output=feedback):
                            button.set_sensitive(False)
                            def complete(result):
                                output.set_text(f"Job {result['id']} · {result['state']}" if result else 'Change unconfirmed · Refresh before retrying')
                            control(body,complete)
                        button.connect('clicked',change)
                        root.append(button)
                    root.append(feedback)
                message = ('Queue full · Not queued' if job['state']=='full' else
                           f"Job {job_id} · {job['state']} · Attempt {job['attempt']}")
                root.append(Gtk.Label(label=message, wrap=True))
            if receipt := incident.get('maintenance'):
                message = (f"Maintenance request {receipt['id']} recorded locally"
                           if receipt['status']=='requested' else 'Maintenance request withheld')
                root.append(Gtk.Label(label=message, wrap=True))
            status = Gtk.Label(
                label=f"Incident {incident['id']} · {incident['status']} · {'Acknowledged' if incident['acknowledged'] else 'Unacknowledged'}"
            )
            root.append(status)
            if incident["canAcknowledge"] and acknowledge:
                payload = dict(
                    principal=plan["principal"],
                    workspace=plan["workspace"]["id"],
                    pin=plan["pin"],
                    binding=reading["id"],
                    id=incident["id"],
                )
                ack = Gtk.Button(label="Acknowledge")

                def submit(button, body=payload, output=status):
                    button.set_sensitive(False)

                    def complete(receipt):
                        if (
                            receipt
                            and receipt.get("id") == body["id"]
                            and receipt.get("acknowledged") is True
                        ):
                            output.set_text(
                                f"Incident {body['id']} · {receipt['status']} · Acknowledged"
                            )
                            button.set_visible(False)
                        else:
                            output.set_text(
                                f"Incident {body['id']} · Acknowledgement unconfirmed"
                            )
                            button.set_sensitive(True)

                    acknowledge(body, complete)

                ack.connect("clicked", submit)
                root.append(ack)
        if "expiresAtMs" in reading:
            import time
            from gi.repository import GLib

            remaining = reading["expiresAtMs"] - time.time_ns() // 1_000_000
            cleared = prefix + "Unavailable" + suffix
            if remaining <= 0:
                label.set_text(cleared)
            else:
                timer = GLib.timeout_source_new(remaining)

                def expire(_, widget=label.weak_ref(), message=cleared):
                    target = widget()
                    if target is not None:
                        target.set_text(message)
                    return GLib.SOURCE_REMOVE

                timer.set_callback(expire)
                timer.attach(None)
                label.weak_ref(timer.destroy)
    return root


def document_controls(app, raw, save, confirm, changed, *, workspace=None):
    """Mount native collection controls. The caller owns content and persistence.

    save(payload, complete) must acknowledge with complete(ok, conflict=False)
    on the GTK thread. Bind selection to this workspace instance only.
    """
    from .command_bar import build
    from .delivery_intent import resolve_commands, SAVE_INTENT, DEFAULT_SAVE
    from gi.repository import GLib

    machine = Workspace()
    timer = None

    def autosave():
        nonlocal timer
        timer = None
        commit()
        return False

    def render(view):
        nonlocal timer
        if timer is not None:
            GLib.source_remove(timer)
            timer = None
        if view["saveAfter"] is not None:
            timer = GLib.timeout_add(view["saveAfter"], autosave)
        buttons["commit"].set_visible(view["failed"] and not view["conflict"])
        buttons["commit"].set_sensitive(view["ticket"] is None)
        buttons["delete"].set_sensitive(view["selected"] is not None)
        buttons["undo"].set_sensitive(view["canUndo"])
        buttons["redo"].set_sensitive(view["canRedo"])
        changed(view)

    header = DocumentHeader(machine, render, app)

    def dispatch(event):
        view = machine.dispatch(event)
        header.refresh(view)
        render(view)
        return view

    def commit():
        current = machine.dispatch({"type": "snapshot"})
        if not current["dirty"] or current["conflict"] or current["ticket"] is not None:
            return
        pending = dispatch({"type": "save"})

        def complete(ok, conflict=False):
            return dispatch(
                {
                    "type": "receipt",
                    "ticket": pending["ticket"],
                    "ok": ok,
                    "conflict": conflict,
                }
            )

        try:
            save(pending["payload"], complete)
        except Exception:
            if machine.dispatch({"type": "snapshot"})["ticket"] == pending["ticket"]:
                complete(False)
            raise

    def guard(command, proceed):
        generation = machine.dispatch({"type": "snapshot"})["generation"]

        def accept():
            current = machine.dispatch({"type": "snapshot"})
            if current["selected"] and current["generation"] == generation:
                proceed()

        confirm(command, accept)

    handlers = {
        "new": lambda: dispatch({"type": "new"}),
        "commit": commit,
        **{
            op: lambda action=op: dispatch(
                {
                    "type": action,
                    "id": machine.dispatch({"type": "snapshot"})["selected"],
                }
            )
            for op in ("undo", "redo")
        },
        "delete": lambda: dispatch(
            {
                "type": "delete",
                "id": machine.dispatch({"type": "snapshot"})["selected"],
                "confirmed": True,
            }
        ),
    }
    groups = []
    for group in resolve_commands(app):
        available = [c for c in group["commands"] if c["id"] in handlers]
        if available:
            groups.append({**group, "commands": available})
    bar, buttons = build(groups, handlers, guard)
    header.root.append(bar)
    dispatch(
        {
            "type": "load",
            "title": app["title"],
            "slot": (workspace or {}).get("documentSlot"),
            "raw": raw,
            "saveIntent": app["intent"]["extensions"].get(SAVE_INTENT, DEFAULT_SAVE),
        }
    )
    return header, buttons, dispatch
