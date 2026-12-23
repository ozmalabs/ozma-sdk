"""Accessible, bounded plain-text terminal for planned program commands."""

from copy import deepcopy
import re


def _plain(value):
    """Strip terminal control characters and keep labels on one line."""
    return (
        "".join(c if c.isprintable() and c not in "\x1b" else " " for c in str(value))
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("\t", " ")
    )


class TerminalProgram:
    """Render and activate program commands without terminal escape sequences."""

    def __init__(
        self, records, *, authorize=None, dispatch=None, confirm=None, state=None
    ):
        self.records = deepcopy(records)
        self.authorize = authorize
        self.dispatch = dispatch
        self.confirm = confirm
        self.state = deepcopy(state)
        self._generation = 0
        self._busy = False
        self._controls = {}
        self._visible = set()

    def set_state(self, state):
        self.state = deepcopy(state)
        self._generation += 1

    def render(self, width=80, height=24, page=0):
        if (
            type(width) is not int
            or type(height) is not int
            or type(page) is not int
            or width < 1
            or height < 1
            or page < 0
        ):
            raise ValueError(
                "width, height and page must be non-negative integers (width/height positive)"
            )
        from .program_intent import plan

        groups = plan(self.records, state=self.state)
        controls = {c["id"]: c for c in self.records["intent"].get("controls", [])}
        labels = {
            n["id"]: n["label"]
            for n in self.records["intent"]["extensions"]["org.ozma.widget-import/1"][
                "nodes"
            ]
        }
        lines = []
        entries = []
        for group in groups:
            entries.append((_plain(group["label"]), None, False))
            for item in group["items"]:
                cid = item["id"]
                enabled = (
                    item["enabled"] is True
                    and callable(self.authorize)
                    and callable(self.dispatch)
                )
                entries.append((_plain(labels[cid]), cid, enabled))
        # Reserve a compact navigation footer inside the caller's bounds.
        body_capacity = max(1, height - (1 if len(entries) > height else 0))
        start = page * max(1, body_capacity)
        selected = entries[start : start + body_capacity]
        self._generation += 1
        self._controls = controls
        self._visible = {cid for _, cid, _ in selected if cid is not None}
        for label, cid, enabled in selected:
            prefix = "  " if cid is None else ("[+] " if enabled else "[-] ")
            lines.append(
                (prefix + ("" if cid is None else "id=" + cid + " ") + label)[:width]
            )
        if len(entries) > start + body_capacity and height > 1:
            lines.append((f"Page {page + 1}; more commands: page={page + 1}")[:width])
        return "\n".join(lines[:height])

    def invoke(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            return False
        if self._busy or key not in self._visible:
            return False
        # Re-plan at activation so current state and command availability govern.
        from .program_intent import plan

        available = {
            i["id"]
            for g in plan(self.records, state=self.state)
            for i in g["items"]
            if i["enabled"] is True
        }
        control = self._controls.get(key)
        if (
            control is None
            or key not in available
            or not callable(self.authorize)
            or not callable(self.dispatch)
        ):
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
        generation = self._generation
        self._busy = True
        try:
            if task.get("confirmation") and (
                not callable(self.confirm)
                or self.confirm(deepcopy(request)) is not True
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


class TerminalEditor:
    """Bounded plain-text view/editor for structured widget models."""

    def __init__(self, model, *, commit=None):
        from .widget_models import validate_model

        self.model = validate_model(model)
        self.commit = commit
        self._visible = {}
        self._generation = 0

    def _entries(self):
        m = self.model
        entries = []
        if m["type"] == "table":
            entries.extend(
                (f"column {i}", value, None) for i, value in enumerate(m["columns"])
            )
            for r, row in enumerate(m["rows"]):
                for c, value in enumerate(row):
                    entries.append((f"[{r},{c}]", value, ("cell", r, c)))
        elif m["type"] == "tree":

            def walk(nodes, depth=0):
                for node in nodes:
                    entries.append(
                        (
                            "  " * depth + node["id"],
                            node["label"],
                            ("rename", node["id"]),
                        )
                    )
                    walk(node["children"], depth + 1)

            walk(m["nodes"])
        elif m["type"] == "document":
            for p, paragraph in enumerate(m["paragraphs"]):
                for r, run in enumerate(paragraph):
                    entries.append(
                        (f"paragraph {p} run {r}", run["text"], ("replace_run", p, r))
                    )
        return entries

    def render(self, width=80, height=24, page=0):
        if (
            type(width) is not int
            or type(height) is not int
            or type(page) is not int
            or width < 1
            or height < 1
            or page < 0
        ):
            raise ValueError(
                "width and height must be positive integers; page must be non-negative"
            )
        entries = self._entries()
        start = page * height
        visible = entries[start : start + height]
        self._generation += 1
        self._visible = {i: item for i, item in enumerate(visible, start)}
        lines = [
            (f"{i} " + _plain(label) + ": " + _plain(value))[:width]
            for i, (label, value, _) in enumerate(visible, start)
        ]
        return "\n".join(lines)

    def edit(self, index, value):
        from .widget_edit import propose_edit

        if (
            type(index) is not int
            or index not in self._visible
            or not callable(self.commit)
        ):
            return False
        _, before, target = self._visible[index]
        if target is None:
            return False
        kind = target[0]
        proposal = {"revision": self.model["revision"], "op": kind}
        if kind == "cell":
            _, row, column = target
            proposal.update(row=row, column=column, before=before, value=value)
        elif kind == "rename":
            _, ident = target
            proposal.update(id=ident, before=before, value=value)
        else:
            _, paragraph, run = target
            old = self.model["paragraphs"][paragraph][run]
            updated = dict(old)
            updated["text"] = value
            proposal.update(paragraph=paragraph, run=run, before=old, value=updated)
        try:
            next_model = propose_edit(self.model, proposal, lambda _: True)
            generation = self._generation
            accepted = self.commit(deepcopy(proposal))
            if generation != self._generation or accepted != next_model:
                return False
        except (ValueError, PermissionError, TypeError):
            return False
        self.model = next_model
        self._visible = {}
        self._generation += 1
        return next_model
