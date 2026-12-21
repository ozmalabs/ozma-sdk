# SPDX-License-Identifier: MIT
"""Privacy-preserving analytical snapshots of a causal ledger."""

from collections import Counter, defaultdict


def report(ledger, through, *, scopes):
    """Summarize ledger history through an inclusive point, restricted to scopes.
    Scope names, kinds, status labels and the caller's cutoff must be safe to disclose.
    """
    if not isinstance(scopes, (set, frozenset, list, tuple)) or not scopes:
        raise ValueError('scopes must explicitly name at least one scope')
    if any(not isinstance(scope, str) or not scope for scope in scopes):
        raise ValueError('scopes must be non-empty strings')
    allowed = frozenset(scopes)
    if len(allowed) != len(scopes):
        raise ValueError('duplicate scopes')

    rows = []
    cursor = None
    found = False
    while True:
        page = ledger.feed(after=cursor, limit=1000) if cursor is not None else ledger.feed(limit=1000)
        if not page:
            break
        for row in page:
            if row['scope'] in allowed:
                rows.append(row)
            if row['point'] == through:
                found = row['scope'] in allowed
                if not found:
                    raise ValueError('unknown ledger cutoff')
                break
        if found:
            break
        cursor = page[-1]['point']
    if not found:
        raise ValueError('unknown ledger cutoff')

    by_point = {row['point']: row for row in rows}
    counts_scope = Counter(row['scope'] for row in rows)
    counts_kind = Counter(row['kind'] for row in rows)
    counts_status = Counter()
    for row in rows:
        ref = row['ref']
        if isinstance(ref, dict) and isinstance(ref.get('status'), str):
            counts_status[ref['status']] += 1

    children = defaultdict(list)
    for row in rows:
        for parent in row['parents']:
            if parent in by_point:
                children[parent].append(row['point'])
    impact = {}
    for row in rows:
        visited = set()
        pending = list(children[row['point']])
        while pending:
            item = pending.pop()
            if item not in visited:
                visited.add(item)
                pending.extend(children[item])
        impact[row['scope']] = impact.get(row['scope'], 0) + len(visited)

    return {
        'through': through,
        'counts': {
            'scope': dict(sorted(counts_scope.items())),
            'kind': dict(sorted(counts_kind.items())),
            'status': dict(sorted(counts_status.items())),
        },
        'impact': dict(sorted(impact.items())),
        'total': len(rows),
    }
