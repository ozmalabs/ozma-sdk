# SPDX-License-Identifier: MIT
"""Describe requirements for selected OzmaPack references without granting authority."""

from dataclasses import asdict, dataclass

from .ozmapack_dependencies import Pin, dependencies


@dataclass(frozen=True)
class Requirement:
    source: str
    survive: tuple  # Each clause names simultaneous losses; all clauses are required.
    cache: tuple  # (scope, 'allow' or 'deny') pairs. Silence is unknown.
    jurisdictions: tuple = ()  # Optional allowed locations for every durable copy.


@dataclass(frozen=True)
class Request:
    pin: Pin
    requirement: Requirement | None


def _names(items, *, empty=False):
    if (type(items) is not tuple or len(items) > 16 or (not empty and not items)
            or any(type(v) is not str or not 0 < len(v) <= 96 or v != v.strip()
                   or not v.isprintable() for v in items)
            or len(set(items)) != len(items)):
        raise ValueError('invalid or duplicate declaration labels')


def _check(rule, scopes):
    if type(rule) is not Requirement:
        raise ValueError('invalid declaration')
    _names((rule.source,))
    _names(rule.jurisdictions, empty=True)
    if type(rule.survive) is not tuple or len(rule.survive) > 16:
        raise ValueError('invalid survival clauses')
    for scenario in rule.survive:
        _names(scenario)
    if type(rule.cache) is not tuple or len(rule.cache) > len(scopes):
        raise ValueError('invalid cache clauses')
    seen = set()
    for entry in rule.cache:
        if type(entry) is not tuple or len(entry) != 2:
            raise ValueError('malformed cache clause')
        scope, decision = entry
        if (type(scope) is not str or type(decision) is not str or scope not in scopes
                or scope in seen or decision not in ('allow', 'deny')):
            raise ValueError('unknown or duplicate cache clause')
        seen.add(scope)


def _summarize(indexes, requests, scopes):
    scenarios = {}
    unknown = []
    restrictions = {}
    cache = {scope: {'allow': [], 'deny': [], 'unspecified': []} for scope in scopes}
    for i in indexes:
        rule = requests[i].requirement
        if rule is None or not rule.survive:
            unknown.append(i)
        if rule is not None:
            for scenario in {tuple(sorted(s)) for s in rule.survive}:
                scenarios.setdefault(scenario, []).append(i)
            if rule.jurisdictions:
                restrictions[i] = set(rule.jurisdictions)
        decisions = dict(rule.cache) if rule else {}
        for scope in scopes:
            cache[scope][decisions.get(scope, 'unspecified')].append(i)
    for row in cache.values():
        row['disagreement'] = bool(row['allow'] and row['deny'])
        row['selected_view'] = ('deny_present' if row['deny'] else
                                'incomplete' if row['unspecified'] else 'all_selected_allow')
    disjoint = bool(restrictions) and not set.intersection(*restrictions.values())
    return dict(survival=[dict(simultaneous_losses=k, requested_by=v) for k, v in sorted(scenarios.items())],
                survival_unspecified=unknown, cache=cache, durable_restriction_sources=list(restrictions),
                incompatible_durable_restrictions=disjoint)


def _selection(pack, expected_package, requests, scopes):
    requests = _validated_requests(pack, expected_package, requests, scopes)
    return requests, dependencies(pack, [r.pin for r in requests])


def _validated_requests(pack, expected_package, requests, scopes, *, owner_limit=128):
    if type(expected_package) is not str or pack.id != expected_package:
        raise ValueError('wrong package')
    _names(scopes)
    if type(requests) not in (list, tuple) or not 1 <= len(requests) <= owner_limit:
        raise ValueError('invalid request count')
    requests = tuple(requests)
    sources = set()
    for request in requests:
        if type(request) is not Request or type(request.pin) is not Pin:
            raise ValueError('invalid request')
        if request.requirement is not None:
            _check(request.requirement, scopes)
            if request.requirement.source in sources:
                raise ValueError('ambiguous declaration ID')
            sources.add(request.requirement.source)
    return requests

def project(pack, expected_package, requests, *, scopes):
    """Report only the supplied requests. Never use this view to authorize a change."""
    requests, inv = _selection(pack, expected_package, requests, scopes)
    return _report(requests, inv, scopes)


def project_large(pack, expected_package, requests, *, scopes, max_blocks, max_edges,
                  max_memberships, max_scope_rows, max_cache_indexes,
                  max_survival_occurrences, max_survival_labels):
    """Expand one complete caller-authorized selection after a bounded local walk.

    All budgets are required. Pilot ceilings for materialized reports are
    independent of the larger counting-only bounds. Survival charges include
    duplicates before canonicalization. No partial reports or authority.
    """
    # The cost module imports the request validator from this module.
    from .ozmapack_requirement_cost import _preflight

    for name, value, cap in (('blocks', max_blocks, 12288),
                             ('edges', max_edges, 131072),
                             ('memberships', max_memberships, 32768),
                             ('scope rows', max_scope_rows, 16384),
                             ('cache indexes', max_cache_indexes, 65536),
                             ('survival occurrences', max_survival_occurrences, 16384),
                             ('survival labels', max_survival_labels, 65536)):
        if type(value) is not int or not 0 <= value <= cap:
            raise ValueError('invalid projection limit: ' + name)
    cost, inv = _preflight(pack, expected_package, requests, scopes=scopes, max_blocks=max_blocks,
                           max_edges=max_edges, max_memberships=max_memberships, max_scope_rows=max_scope_rows,
                           max_cache_indexes=max_cache_indexes, max_survival_occurrences=max_survival_occurrences,
                           max_survival_labels=max_survival_labels)
    return _report(cost.requests, inv, cost.scopes)


def _report(requests, inv, scopes):
    pins = [dict(index=i, root=inv.roots[i], blocks=[], **asdict(r)) for i, r in enumerate(requests)]
    blocks = {}
    for digest, block in inv.blocks.items():
        for i in block.references:
            pins[i]['blocks'].append(digest)
        blocks[digest] = dict(kind='branch' if block.height else 'leaf', references=block.references,
                              root_for=[i for i in block.references if inv.roots[i] == digest],
                              **_summarize(block.references, requests, scopes))
    return dict(package_id=inv.package_id, coverage='supplied requests only',
                authority='none', cache_scopes=scopes, pins=pins, blocks=blocks)
