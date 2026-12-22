"""Local GTK review and authoring of private provider-admin intent files."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

SCHEMA = "org.ozma.provider-admin/1"
FIELDS = {
    "guard": ("ledger", "authority", "installation", "epoch"),
    "recover": ("ledger", "authority", "installation", "epoch"),
    "move": ("source", "target", "replica", "installation", "nonce"),
    "sync": ("binding", "pin", "capacity", "installation", "archive"),
    "revoke": ("ledger", "handle"),
    "replicate": ("source", "replica"),
}


def invoke(binary, path, approval=None):
    args = [str(binary), "provider", "plan", str(path)]
    if approval is not None:
        args.extend(["--approve", approval])
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError(result.stderr[:512].strip() or "Provider operation failed")
    return json.loads(result.stdout)


def write_plan(path, operation, values):
    if operation not in FIELDS or set(values) != set(FIELDS[operation]):
        raise ValueError("Incomplete operation fields")
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    payload = {"schema": SCHEMA, "operation": operation, **values}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(payload, stream, separators=(",", ":"))
        stream.write("\n")
    return path


def issue_credential(binary, ledger, pin, ttl, capacity, output, reader=False):
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    command = [
        str(binary),
        "provider",
        "issue-reader" if reader else "issue",
        str(ledger),
        pin,
        "--ttl",
        str(ttl),
        "--capacity",
        str(capacity),
    ]
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    credential = None
    try:
        with os.fdopen(fd, "w") as stream:
            result = subprocess.run(command, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise ValueError(
                    "Credential operation failed; check ledger, scope and capacity"
                )
            credential = json.loads(result.stdout)
            json.dump(credential, stream, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        output.unlink(missing_ok=True)
        if credential:
            subprocess.run(
                [binary, "provider", "revoke", ledger, credential["handle"]],
                capture_output=True,
                check=True,
                timeout=60,
            )
        raise
    return {"handle": credential.get("handle", "issued"), "status": "saved"}


def window(app, binary, path, executor, new=False, credential_mode=None):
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
    heading = Gtk.Label(
        label="Issue provider credential"
        if credential_mode
        else "Create provider operation"
        if new
        else "Review provider operation",
        xalign=0,
    )
    heading.add_css_class("title-2")
    box.append(heading)
    fields = {}
    operation = Gtk.DropDown.new_from_strings(list(FIELDS)) if new else None
    if credential_mode:
        box.append(
            Gtk.Label(
                label=f"{credential_mode} credential → {path}", wrap=True, xalign=0
            )
        )
        entries = {}
        for key in ("ledger", "pin", "ttl", "capacity"):
            entry = Gtk.Entry(placeholder_text=key)
            entries[key] = entry
            box.append(entry)
        confirm_issue = Gtk.CheckButton(
            label="I explicitly confirm issuing this credential."
        )
        box.append(confirm_issue)

        def issue(_):
            if not confirm_issue.get_active():
                return
            issue_button.set_sensitive(False)
            values = [entry.get_text() for entry in entries.values()]
            confirm_issue.set_active(False)
            future = executor.submit(
                issue_credential, binary, *values, path, credential_mode == "reader"
            )

            def done(f):
                try:
                    value = f.result()
                    status.set_text(
                        "Credential "
                        + value["handle"]
                        + ": "
                        + value["status"]
                        + " (secret saved privately)"
                    )
                except Exception as error:
                    status.set_text(str(error))
                issue_button.set_sensitive(True)
                return False

            future.add_done_callback(lambda f: GLib.idle_add(done, f))

        issue_button = Gtk.Button(label="Issue credential")
        issue_button.connect("clicked", issue)
        box.append(issue_button)
        status = Gtk.Label(xalign=0, wrap=True)
        box.append(status)
        for entry in entries.values():
            entry.connect("changed", lambda *_: confirm_issue.set_active(False))
        return win
    elif new:
        box.append(operation)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(form)

        def populate(*_):
            while child := form.get_first_child():
                form.remove(child)
            fields.clear()
            for key in FIELDS[operation.get_selected_item().get_string()]:
                entry = Gtk.Entry(placeholder_text=key)
                fields[key] = entry
                form.append(entry)

        operation.connect("notify::selected", populate)
        populate()
        create = Gtk.Button(label="Create private plan")
        box.append(create)

        def make_plan(_):
            try:
                op = operation.get_selected_item().get_string()
                write_plan(path, op, {k: v.get_text() for k, v in fields.items()})
                status.set_text("Private plan created. Review it before execution.")
                create.set_sensitive(False)
                for item in (operation, form, create):
                    item.set_visible(False)
                heading.set_text("Review provider operation")
                review.set_sensitive(True)
                review.emit("clicked")
            except Exception as error:
                status.set_text(str(error))

        create.connect("clicked", make_plan)
    else:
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
    review.set_sensitive(not new)
    confirm.set_sensitive(False)
    execute.set_sensitive(False)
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
    if not new:
        start(None, False)
    return win


def main():
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--binary", required=True, type=Path)
    p.add_argument("--new", action="store_true", help="create a private plan")
    p.add_argument("--issue", action="store_true", help="issue a dispatch credential")
    p.add_argument(
        "--issue-reader",
        action="store_true",
        help="issue an evidence reader credential",
    )
    args = p.parse_args()
    app = Gtk.Application()
    with ThreadPoolExecutor(max_workers=1) as executor:
        if sum((args.new, args.issue, args.issue_reader)) > 1:
            p.error("choose only one credential type")
        mode = "reader" if args.issue_reader else "dispatch" if args.issue else None
        app.connect(
            "activate",
            lambda a: window(
                a,
                args.binary.resolve(strict=True),
                args.plan.absolute(),
                executor,
                args.new,
                mode,
            ).present(),
        )
        app.run([])


if __name__ == "__main__":
    main()
