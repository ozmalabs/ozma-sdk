"""Project admitted widget records into a small, declarative button plan."""

import re

from .widget_intent import validate_records


def plan(records, *, rules=None, state=None):
    """Return button groups without adding authority or application-specific policy."""
    admitted = validate_records(records)
    if rules is None:
        rules = {}
    if state is None:
        state = {}
    if not isinstance(rules, dict) or not isinstance(state, dict):
        raise ValueError("invalid planner inputs")
    if len(state) > 256 or any(
        not isinstance(k, str) or type(v) is not bool for k, v in state.items()
    ):
        raise ValueError("invalid state facts")

    nodes = admitted["intent"]["extensions"]["org.ozma.widget-import/1"]["nodes"]
    by_id = {node["id"]: node for node in nodes}
    button_ids = {
        c["id"] for c in admitted["intent"]["controls"] if c["activation"] == "discrete"
    }
    if rules.keys() - button_ids:
        raise ValueError("unknown button rule")

    def facts(value):
        if (
            not isinstance(value, dict)
            or len(value) > 256
            or any(
                not isinstance(k, str) or type(v) is not bool for k, v in value.items()
            )
        ):
            raise ValueError("invalid condition facts")
        return value

    normalized = {}
    shortcuts = set()
    for key, rule in rules.items():
        if not isinstance(rule, dict) or rule.keys() - {
            "primary",
            "shortcut",
            "when",
            "visible_when",
        }:
            raise ValueError("invalid button rule")
        if "primary" in rule and type(rule["primary"]) is not bool:
            raise ValueError("invalid primary rule")
        shortcut = rule.get("shortcut")
        if "shortcut" in rule:
            if (
                not isinstance(shortcut, str)
                or not re.fullmatch("[a-z]", shortcut)
                or shortcut in shortcuts
            ):
                raise ValueError("invalid or duplicate shortcut")
            shortcuts.add(shortcut)
        normalized[key] = (
            rule.get("primary"),
            shortcut,
            facts(rule["when"]) if "when" in rule else {},
            facts(rule["visible_when"]) if "visible_when" in rule else {},
        )

    def satisfied(condition):
        return all(state.get(name) is value for name, value in condition.items())

    def active(node):
        current = node
        while current is not None:
            if (
                not current["visible"]
                or not current["enabled"]
                or current["role"] == "unsupported"
            ):
                return False
            current = by_id.get(current["parent"])
        return True

    collected = {}
    for node in nodes:
        if node["id"] not in button_ids:
            continue
        key = node["id"]
        parent = by_id.get(node["parent"])
        while parent is not None and parent["role"] not in ("group", "window"):
            parent = by_id.get(parent["parent"])
        if parent is None:
            group_id, label = key, node["label"]
        else:
            group_id, label = parent["id"], parent["label"]
        explicit, shortcut, when, visible_when = normalized.get(
            key, (None, None, {}, {})
        )
        if not satisfied(visible_when):
            continue
        enabled = active(node) and satisfied(when)
        collected.setdefault(group_id, {"id": group_id, "label": label, "items": []})[
            "items"
        ].append(
            {
                "id": key,
                "primary": bool(explicit),
                "shortcut": shortcut,
                "enabled": enabled,
            }
        )

    groups = []
    for group in collected.values():
        items = group["items"]
        if not any(item["primary"] for item in items):
            items[0]["primary"] = rules.get(items[0]["id"], {}).get("primary", True)
        items.sort(key=lambda item: not item["primary"])
        groups.append(group)
    return [group for group in groups if group["items"]]
