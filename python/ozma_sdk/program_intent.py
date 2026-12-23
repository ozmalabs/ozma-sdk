"""Project admitted widget records into a small, declarative button plan."""

import re
import json
from copy import deepcopy
from graphlib import TopologicalSorter

from .widget_intent import validate_records, identifier

PROFILE = "org.ozma.program-commands/1"


def compile_commands(intent, rules, resources=None, transitions=None):
    """Compile task relationships into one portable, ordered command plan."""
    if not isinstance(rules, dict) or len(json.dumps(rules, ensure_ascii=True)) > 65536:
        raise ValueError("invalid command rules")
    buttons = {c["id"] for c in intent["controls"] if c["activation"] == "discrete"}
    if rules.keys() - buttons:
        raise ValueError("unknown command")
    graph = {}
    normalized = {}
    domains = {}
    for key in sorted(buttons):
        spec = deepcopy(rules.get(key, {}))
        if type(spec) != dict:
            raise ValueError("command rule required")
        requires = spec.pop("requires", [])
        if (
            type(requires) != list
            or any(type(k) != str or k not in buttons for k in requires)
            or len(set(requires)) != len(requires)
        ):
            raise ValueError("invalid prerequisites")
        graph[key] = requires
        if "domain" in spec:
            domains[key] = identifier(spec.pop("domain"))
        normalized[key] = spec
    if transitions:
        for key in transitions["transitions"]:
            conditions = normalized[key].setdefault("when", {})
            if (
                type(conditions) != dict
                or conditions.setdefault("eligible." + key, True) is not True
            ):
                raise ValueError("invalid eligibility condition")
    for name, resource in sorted((resources or {}).items()):
        owner = resource["producer"]
        domains.setdefault(owner, resource["domain"])
        for key in resource["consumers"]:
            if owner not in graph[key]:
                graph[key].append(owner)
    # Dependencies are host facts, never proof of a grant or observed side effects.
    order = list(TopologicalSorter(graph).static_order())
    for key in order:
        parents = graph[key]
        if parents:
            inherited = {domains.get(k) for k in parents}
            if len(inherited) == 1 and None not in inherited:
                domains.setdefault(key, next(iter(inherited)))
            conditions = normalized[key].setdefault("when", {})
            if not isinstance(conditions, dict):
                raise ValueError("invalid conditions")
            for parent in parents:
                fact = "completed." + parent
                if conditions.setdefault(fact, True) is not True:
                    raise ValueError("contradictory prerequisite")
    nodes = intent["extensions"]["org.ozma.widget-import/1"]["nodes"]
    labels = {n["id"]: n["label"] for n in nodes}
    groups = {}
    for n in nodes:
        key = n["id"]
        if key not in buttons:
            continue
        domain = domains.get(key)
        group = "domain:" + domain if domain else n["parent"] or key
        label = domain if domain else labels[group] or "Actions"
        groups.setdefault(group, dict(id=group, label=label, members=[]))[
            "members"
        ].append(key)
    for group in groups.values():
        members = group["members"]
        # Stable dependency order preserves authored order among independent tasks.
        pending = list(members)
        members.clear()
        remaining = set(pending)
        while pending:
            key = next(k for k in pending if not remaining.intersection(graph[k]))
            pending.remove(key)
            remaining.remove(key)
            members.append(key)
    _project(intent, normalized, {}, list(groups.values()))
    return dict(
        rules=deepcopy(rules), conditions=normalized, groups=list(groups.values())
    )


def plan(records, *, rules=None, state=None):
    """Return button groups without adding authority or application-specific policy."""
    admitted = validate_records(records)
    intent = admitted["intent"]
    profile = intent["extensions"].get(PROFILE)
    if profile is not None:
        if rules is not None and rules != profile["rules"]:
            raise ValueError("cannot override admitted command rules")
    else:
        profile = compile_commands(intent, {} if rules is None else rules)
    return _project(intent, profile["conditions"], state, profile["groups"])


def _project(intent, rules, state, groups):
    if state is None:
        state = {}
    if not isinstance(rules, dict) or not isinstance(state, dict):
        raise ValueError("invalid planner inputs")
    if len(state) > 256 or any(
        not isinstance(k, str) or type(v) is not bool for k, v in state.items()
    ):
        raise ValueError("invalid state facts")

    nodes = intent["extensions"]["org.ozma.widget-import/1"]["nodes"]
    by_id = {node["id"]: node for node in nodes}
    button_ids = {c["id"] for c in intent["controls"] if c["activation"] == "discrete"}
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
    for group, key in ((g, k) for g in groups for k in g["members"]):
        node = by_id[key]
        group_id, label = group["id"], group["label"]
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
