"""Local GTK review of private provider-admin intent files."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess


def invoke(binary, path, approval=None):
    args = [str(binary), "provider", "plan", str(path)]
    if approval is not None:
        args.extend(["--approve", approval])
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError(result.stderr[:512].strip() or "Provider operation failed")
    return json.loads(result.stdout)


def window(app, binary, path, executor):
    from gi.repository import Gtk, GLib

    win = Gtk.ApplicationWindow(
        application=app,
        title="Provider administration",
        default_width=700,
        default_height=480,
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    for side in ["top", "bottom", "start", "end"]:
        getattr(box, "set_margin_" + side)(20)
    win.set_child(box)
    heading = Gtk.Label(label="Review provider operation", xalign=0)
    heading.add_css_class("title-2")
    box.append(heading)
    box.append(Gtk.Label(label=str(path), selectable=True, wrap=True, xalign=0))
    details = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.CHAR)
    scroll = Gtk.ScrolledWindow(vexpand=True)
    scroll.set_child(details)
    box.append(scroll)
    status = Gtk.Label(xalign=0, wrap=True)
    box.append(status)
    confirm = Gtk.CheckButton(
        label="I reviewed the operation, installation and destination."
    )
    box.append(confirm)
    actions = Gtk.Box(spacing=12)
    box.append(actions)
    review = Gtk.Button(label="Reload plan")
    execute = Gtk.Button(label="Approve and execute")
    actions.append(review)
    actions.append(execute)
    approval = None

    def finish(future, executing):
        nonlocal approval
        review.set_sensitive(True)
        try:
            result = future.result()
        except Exception as error:
            status.set_text(
                (
                    "Outcome unconfirmed. Inspect provider status before retrying. "
                    if executing
                    else "Cannot review. "
                )
                + str(error)
            )
            return False
        details.get_buffer().set_text(json.dumps(result, indent=2))
        if executing:
            status.set_text(
                "Operation returned the result above. Reload to review another execution."
            )
        else:
            approval = result["approval"]
            confirm.set_sensitive(True)
            status.set_text(
                "Approval checks the plan bytes. Referenced files may change. Move retires the source; recovery fences the previous owner."
            )
        return False

    def start(_, executing):
        nonlocal approval
        if executing and (not approval or not confirm.get_active()):
            return
        token = approval if executing else None
        approval = None
        confirm.set_active(False)
        confirm.set_sensitive(False)
        review.set_sensitive(False)
        execute.set_sensitive(False)
        details.get_buffer().set_text("")
        status.set_text("Executing…" if executing else "Reading plan…")
        executor.submit(invoke, binary, path, token).add_done_callback(
            lambda f: GLib.idle_add(finish, f, executing)
        )

    confirm.connect(
        "toggled", lambda b: execute.set_sensitive(bool(approval and b.get_active()))
    )
    review.connect("clicked", start, False)
    execute.connect("clicked", start, True)
    start(None, False)
    return win


def main():
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--binary", required=True, type=Path)
    args = p.parse_args()
    app = Gtk.Application()
    with ThreadPoolExecutor(max_workers=1) as executor:
        app.connect(
            "activate",
            lambda a: window(
                a, args.binary.resolve(strict=True), args.plan.absolute(), executor
            ).present(),
        )
        app.run([])


if __name__ == "__main__":
    main()
