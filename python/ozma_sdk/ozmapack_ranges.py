# SPDX-License-Identifier: MIT
"""Project a trusted assess_resource snapshot onto selected stored byte intervals."""

from .ozmapack import CHUNK, FANOUT, _hash, _require
from .ozmapack_dependencies import Dependency, Inventory, Pin
from .ozmapack_protection import Block, _digest, _time
from .ozmapack_requirements import Request, _check, _names, _summarize


def _result(gaps):
    return 'unproven' if gaps else 'supported'


def _check_tree(inventory, report, now):
    _time(now)
    _require(type(inventory) is Inventory and type(report) is dict and type(report['request']) is Request,
             'expected inventory and resource report')
    pin = report['request'].pin
    _time(report['as_of'])
    _require(type(report['requested_losses']) is int and 0 <= report['requested_losses'] <= 8,
             'invalid loss count')
    root = report['root']
    _digest(root)
    _require(type(pin) is Pin and inventory.pins == (pin,) and inventory.roots == (root,)
             and inventory.package_id == report['package_id'] and report['as_of'] == now
             and report['authority'] == 'none'
             and report['coverage'] == 'one pinned stored tree only; excludes catalog and bootstrap',
             'stale or mismatched resource scope')
    tree = inventory.blocks
    rows = report['blocks']
    _require(type(tree) is dict and type(rows) is dict and 1 <= len(tree) <= 8192
             and root in tree and tree.keys() == rows.keys(), 'incomplete block set')
    _names(report['cache_scopes'])
    if report['request'].requirement is not None:
        _check(report['request'].requirement, report['cache_scopes'])
    clauses = _summarize((0,), (report['request'],), report['cache_scopes'])
    _require(clauses == report['declarations'] and len(clauses['survival']) <= 16,
             'mismatched declarations')
    gaps = [[] for _ in clauses['survival']]
    recovery, count = [], []
    edges = evidence = 0
    referenced = {root}
    for key in rows:
        dep = tree[key]
        _digest(key)
        _require(type(dep) is Dependency and type(dep.height) is int and 0 <= dep.height <= 16
                 and type(dep.logical_bytes) is int and 0 <= dep.logical_bytes < 2**63
                 and dep.references == (0,) and type(dep.children) is tuple
                 and len(dep.children) <= FANOUT and bool(dep.children) == bool(dep.height),
                 'invalid dependency')
        edges += len(dep.children)
        _require(edges <= 65536, 'dependency edge limit')
        if dep.height:
            children = []
            for child in dep.children:
                _digest(child)
                referenced.add(child)
                node = tree[child]
                _require(node.height == dep.height - 1 and node.logical_bytes > 0, 'invalid child')
                children.append((child, node.logical_bytes))
            _require(sum(n for _, n in children) == dep.logical_bytes
                     and _hash(['branch', children]) == key, 'mismatched branch')
        else:
            _require(dep.logical_bytes == dep.block_bytes <= CHUNK, 'invalid leaf')
        row = rows[key]
        counts = row['count_assessment']
        _time(counts['as_of'])
        evidence += sum(len(counts[k]) for k in ('durable', 'cache', 'excluded'))
        _require(evidence <= 8192 and len(counts['durable']) <= 128, 'evidence bound')
        _require(row['kind'] == ('branch' if dep.height else 'leaf') and counts['as_of'] == now
                 and counts['requested_losses'] == report['requested_losses']
                 and counts['block'] == Block(pin.generation, pin.revision, key, dep.logical_bytes, dep.height),
                 'mismatched block assessment')
        for obs, binding in counts['durable']:
            _require(obs.block == counts['block'] and obs.role == 'durable' and obs.state == 'verified'
                     and obs.binding == binding.identity and obs.incarnation == binding.incarnation
                     and binding.domains and obs.observed <= now < obs.expires
                     and binding.observed <= now < binding.expires, 'stale durable evidence')
        _require(counts['durable'] or counts['recovery'] == 'unproven', 'missing durable evidence')
        _require(counts['recovery'] == ('unproven' if counts['first_gap'] == () else 'supported')
                 and counts['survival'] == ('supported' if counts['first_gap'] is None else 'unproven'),
                 'inconsistent block outcome')
        if counts['recovery'] != 'supported':
            recovery.append(key)
        if counts['survival'] != 'supported':
            count.append(key)
        _require(len(row['named']) == len(gaps), 'missing named results')
        for i, clause in enumerate(clauses['survival']):
            scenario = row['named'][i]
            _require(all(scenario[k] == v for k, v in clause.items())
                     and scenario['survival'] in ('supported', 'unproven')
                     and (scenario['survival'] == 'unproven' or (not scenario['unknown_domains']
                          and counts['recovery'] == 'supported')),
                     'mismatched named result')
            if scenario['survival'] != 'supported':
                gaps[i].append(key)
    _require(referenced == tree.keys(), 'unreachable dependency')
    expected = tuple(dict(**c, survival=_result(g), gaps=tuple(g))
                     for c, g in zip(clauses['survival'], gaps))
    _require(report['recovery_gaps'] == tuple(recovery) and report['recovery'] == _result(recovery)
             and report['count_gaps'] == tuple(count) and report['count_survival'] == _result(count)
             and report['named'] == expected, 'inconsistent resource summary')
    return set(recovery), set(count), tuple(map(set, gaps))


def assess_ranges(inventory, report, ranges, *, now):
    """Use one trusted single-pin inventory and its same-instant resource report.

    Ranges are nonempty (offset, length) pairs within the stored representation.
    No provider calls, payload reads, evidence renewal or access decisions.
    """
    _require(type(ranges) is tuple and 1 <= len(ranges) <= 128, 'invalid range count')
    try:
        recovery, count, named = _check_tree(inventory, report, now)
    except (KeyError, IndexError, AttributeError, TypeError) as exc:
        raise ValueError('incomplete inventory or report') from exc
    tree, root = inventory.blocks, report['root']
    size = tree[root].logical_bytes
    work = memberships = 0
    results = []
    for pair in ranges:
        _require(type(pair) is tuple and len(pair) == 2 and all(type(v) is int for v in pair)
                 and 0 <= pair[0] < size and 0 < pair[1] <= size - pair[0], 'invalid byte range')
        offset, length = pair
        touched, complete = {}, set()

        def visit(key, lo, hi):
            nonlocal work, memberships
            if key in complete:
                return
            node = tree[key]
            if key not in touched:
                memberships += 1
                _require(memberships <= 65536, 'range membership limit')
                touched[key] = None
            if lo == 0 and hi == node.logical_bytes:
                complete.add(key)
            start = 0
            for child in node.children:
                work += 1
                _require(work <= 1048576, 'range traversal limit')
                end = start + tree[child].logical_bytes
                if end > lo:
                    visit(child, max(0, lo - start), min(hi, end) - start)
                if end >= hi:
                    break
                start = end

        visit(root, offset, offset + length)
        def intersect(missing):
            return tuple(key for key in touched if key in missing)

        current, lost = intersect(recovery), intersect(count)
        scenarios = []
        for clause, missing in zip(report['declarations']['survival'], named):
            gaps = intersect(missing)
            scenarios.append(dict(**clause, gaps=gaps, survival=_result(gaps)))
        results.append(dict(offset=offset, length=length, dependencies=tuple(touched),
                            recovery=_result(current), recovery_gaps=current,
                            count_survival=_result(lost), count_gaps=lost, named=tuple(scenarios)))
    affected = {key for row in results for key in row['dependencies']
                if key in recovery or key in count or any(key in gaps for gaps in named)}
    return dict(package_id=inventory.package_id, request=report['request'], root=root, as_of=now,
                gap_details={key: report['blocks'][key] for key in sorted(affected)},
                requested_losses=report['requested_losses'], ranges=tuple(results),
                coverage='selected stored byte ranges only; excludes catalog and bootstrap', authority='none')
