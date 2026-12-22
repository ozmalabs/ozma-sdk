"""Generic GTK4 command bar for SDK-provided command groups."""

from gi import require_version

require_version("Gtk", "4.0")
from gi.repository import Gtk


def build(groups, handlers, confirm):
    """Build a horizontal command bar.

    ``confirm`` is called as ``confirm(command, proceed)`` for commands that
    require confirmation.  Calling ``proceed`` more than once has no effect.
    """
    if not isinstance(groups, list) or not groups:
        raise ValueError("groups must be a list")
    if not isinstance(handlers, dict):
        raise ValueError("handlers must be a dictionary")

    group_ids = set()
    command_ids = set()
    needs_confirmation = False
    # Validate the complete description before creating any GTK widgets.
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"id", "label", "commands"}:
            raise ValueError("malformed command group")
        group_id, label, commands = group["id"], group["label"], group["commands"]
        if not isinstance(group_id, str) or not group_id or group_id in group_ids:
            raise ValueError("invalid or duplicate group id")
        if not isinstance(label, str) or not label:
            raise ValueError("group label must be a non-empty string")
        if not isinstance(commands, list) or not commands:
            raise ValueError("groups must contain at least one command")
        group_ids.add(group_id)
        for command in commands:
            if not isinstance(command, dict) or set(command) != {
                "id",
                "label",
                "confirmation",
            }:
                raise ValueError("malformed command")
            command_id = command["id"]
            command_label = command["label"]
            confirmation = command["confirmation"]
            if (
                not isinstance(command_id, str)
                or not command_id
                or command_id in command_ids
            ):
                raise ValueError("invalid or duplicate command id")
            if not isinstance(command_label, str) or not command_label:
                raise ValueError("command label must be a non-empty string")
            if not isinstance(confirmation, bool):
                raise ValueError("command confirmation must be a boolean")
            if not callable(handlers.get(command_id)):
                raise ValueError("missing or non-callable command handler")
            needs_confirmation = needs_confirmation or confirmation
            command_ids.add(command_id)

    if needs_confirmation and not callable(confirm):
        raise ValueError("confirmation callback is required")

    root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    buttons = {}
    for group in groups:
        frame = Gtk.Frame(label=group["label"])
        frame.set_tooltip_text(group["label"])
        frame.set_accessible_role(Gtk.AccessibleRole.GROUP)
        frame.update_property([Gtk.AccessibleProperty.LABEL], [group["label"]])
        contents = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for command in group["commands"]:
            command_id = command["id"]
            button = Gtk.Button(label=command["label"])
            button.set_tooltip_text(command["label"])
            handler = handlers[command_id]

            def activate(_button, cmd=command.copy(), callback=handler):
                if not cmd["confirmation"]:
                    callback()
                    return
                state = [False]

                def proceed():
                    if not state[0]:
                        state[0] = True
                        callback()

                confirm(cmd.copy(), proceed)

            button.connect("clicked", activate)
            contents.append(button)
            buttons[command_id] = button
        frame.set_child(contents)
        root.append(frame)

    return root, buttons
