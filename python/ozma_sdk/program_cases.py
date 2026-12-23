"""Deterministic bounded scenarios for finite program transitions."""

from collections import deque
from copy import deepcopy

from .widget_intent import validate_records


class CaseLimitError(ValueError):
    """The complete deterministic scenario set exceeds a declared bound."""


def generate_cases(records):
    """Generate paths through the transition state space, including rejected edges.

    Each distinct (state, completed-command set) is expanded once in BFS order.
    A transition edge is represented whether accepted or rejected; rejected
    edges are retained as executable negative checks at the current version.
    """
    records = validate_records(records)
    app, spec = records["application"], records["application"]["transitions"]
    actions = spec["transitions"]
    if spec.get("balances"):
        raise ValueError("multi-item transfers require dedicated scenarios")
    rules = records["intent"]["extensions"]["org.ozma.program-commands/1"]["rules"]
    dependents = {key: set() for key in actions}
    for resource in app.get("resources", {}).values():
        dependents.setdefault(resource["producer"], set()).update(resource["consumers"])
    for key, rule in rules.items():
        for parent in rule.get("requires", []):
            dependents.setdefault(parent, set()).add(key)

    queue = deque([(deepcopy(spec["initial"]), frozenset(), [])])
    seen = {(tuple(sorted(spec["initial"].items())), frozenset())}
    cases = []
    while queue:
        state, completed, path = queue.popleft()
        facts = {"completed." + key: True for key in completed}
        for key, action in actions.items():
            after = state | action["set"]
            facts["eligible." + key] = action[
                "when"
            ].items() <= state.items() and not any(
                p.items() <= after.items() for p in spec["forbidden"]
            )
        for key in sorted(actions):
            rule = rules.get(key, {})
            accepted = (
                facts["eligible." + key]
                and all(
                    parent in completed
                    for parent, children in dependents.items()
                    if key in children
                )
                and all(
                    rule.get(cond, {}).items() <= facts.items()
                    for cond in ("when", "visible_when")
                )
            )
            result_state = state | actions[key]["set"] if accepted else state
            next_completed = set(completed)
            if accepted:
                pending = set(actions[key]["invalidate"]) | dependents.get(key, set())
                invalid = set()
                while pending:
                    item = pending.pop()
                    if item not in invalid:
                        invalid.add(item)
                        pending.update(dependents.get(item, set()) - invalid)
                next_completed.difference_update(invalid)
                next_completed.add(key)
            step = {
                "control": key,
                "accepted": accepted,
                "state": deepcopy(result_state),
            }
            candidate = path + [step]
            if len(candidate) > 128:
                raise CaseLimitError("program case exceeds 128 steps")
            cases.append(candidate)
            if accepted:
                signature = (
                    tuple(sorted(result_state.items())),
                    frozenset(next_completed),
                )
                if signature not in seen:
                    seen.add(signature)
                    queue.append((result_state, frozenset(next_completed), candidate))
        if len(cases) > 64:
            raise CaseLimitError("program case generation exceeds 64 cases")
    if not cases:
        raise CaseLimitError("program has no transition cases")
    return cases


def generate_transfer_cases(records):
    """Generate bounded two-item transfer scenarios from balance/action data."""
    records = validate_records(records)
    spec = records["application"]["transitions"]
    balances = spec.get("balances", {})
    if not balances:
        raise ValueError("transfer scenarios require balances")
    actions = spec["transitions"]
    # Only reversible, initially enabled, state-preserving transfers can be
    # driven repeatedly to a numeric boundary without workflow setup.
    initial = spec["initial"]
    rules = records["intent"]["extensions"]["org.ozma.program-commands/1"]["conditions"]
    keys = sorted(k for k, a in actions.items() if a.get("adjust"))
    cases = []
    for i, left in enumerate(keys):
        for right in keys[i + 1 :]:
            a, b = [actions[k]["adjust"] for k in (left, right)]
            if set(a) != set(b) or any(a[k] != -b[k] for k in a):
                continue
            for key in (left, right):
                rule = rules[key]
                action = actions[key]
                if (
                    rule.get("requires")
                    or rule.get("visible_when")
                    or rule.get("when") != {"eligible." + key: True}
                    or not action["when"].items() <= initial.items()
                    or initial | action["set"] != initial
                ):
                    raise CaseLimitError(
                        "stateful transfers require explicit scenarios"
                    )
            capacity = min(
                min(
                    bounds["max"] - bounds["initial"], bounds["initial"] - bounds["min"]
                )
                // abs(a[k])
                for k, bounds in balances.items()
                if k in a
            )
            if capacity > 127:
                raise CaseLimitError("transfer boundary exceeds 128 steps")
            cases.extend(
                [
                    dict(transfer=[left, left], reason="unbalanced"),
                    dict(transfer=[right, right], reason="unbalanced"),
                    dict(transfer=[left, right], reason="stale"),
                    dict(transfer=[left, right], reason="bounds", prefix=capacity),
                ]
            )
            if len(cases) > 64:
                raise CaseLimitError("too many transfer cases")
    if not cases:
        raise CaseLimitError("no balanced two-item transfer actions")
    return cases
