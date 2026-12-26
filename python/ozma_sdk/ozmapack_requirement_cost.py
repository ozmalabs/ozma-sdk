# SPDX-License-Identifier: MIT
"""Count selected requirement expansion without creating block summaries."""

from dataclasses import dataclass

from .ozmapack_dependencies import dependencies_large
from .ozmapack_requirements import _validated_requests


@dataclass(frozen=True)
class RequirementCost:
    package_id: str
    requests: tuple
    scopes: tuple
    roots: tuple
    blocks: int
    edges: int
    memberships: int
    leaf_memberships: int
    scope_rows: int
    cache_indexes: int
    survival_occurrences: int  # raw clauses across memberships, including repeats
    survival_labels: int       # raw labels across those occurrences
    requested_by_indexes: int  # distinct scenarios per owner and block
    survival_rows: int         # distinct scenarios per block
    emitted_labels: int        # simultaneous_losses entries in those rows
    unspecified_indexes: int   # survival_unspecified
    restriction_indexes: int   # durable_restriction_sources
    authority: str = 'none'
    coverage: str = 'supplied requests only'


def requirement_cost(pack, expected_package, requests, *, scopes, max_blocks, max_edges,
                     max_memberships, max_scope_rows, max_cache_indexes,
                     max_survival_occurrences, max_survival_labels) -> RequirementCost:
    """Measure one complete local selection, never a sample or policy decision.

    Traversal uses dependencies_large. Expansion limits count block-scope
    rows, owner-scope indexes, raw owner-clause occurrences and their labels.
    Their ceilings follow from the inventory caps and 16-wide declarations.
    Excess raises ValueError; no summary, partial cost or grant is returned.
    """
    cost, _ = _preflight(pack, expected_package, requests, scopes=scopes, max_blocks=max_blocks,
                         max_edges=max_edges, max_memberships=max_memberships, max_scope_rows=max_scope_rows,
                         max_cache_indexes=max_cache_indexes, max_survival_occurrences=max_survival_occurrences,
                         max_survival_labels=max_survival_labels)
    return cost


def _preflight(pack, expected_package, requests, *, scopes, max_blocks, max_edges,
               max_memberships, max_scope_rows, max_cache_indexes,
               max_survival_occurrences, max_survival_labels):
    """Keep the exact inventory for immediate use within the calling operation."""
    for name, value, cap in (('scope rows', max_scope_rows, 32768 * 16),
                             ('cache indexes', max_cache_indexes, 262144 * 16),
                             ('survival occurrences', max_survival_occurrences, 262144 * 16),
                             ('survival labels', max_survival_labels, 262144 * 16 * 16)):
        if type(value) is not int or not 0 <= value <= cap:
            raise ValueError('invalid limit: ' + name)
    requests = _validated_requests(pack, expected_package, requests, scopes)
    inv = dependencies_large(pack, expected_package, [r.pin for r in requests],
                             max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships)
    scope_rows = len(inv.blocks) * len(scopes)
    if scope_rows > max_scope_rows:
        raise ValueError('scope row limit')
    memberships = sum(len(b.references) for b in inv.blocks.values())
    cache_indexes = memberships * len(scopes)
    if cache_indexes > max_cache_indexes:
        raise ValueError('cache index limit')

    # Aggregate equal owner sets. Repeated child slots already coalesce in
    # the inventory; distinct request positions must never be coalesced.
    groups = {}
    edges = leaf_memberships = 0
    for block in inv.blocks.values():
        refs = block.references
        groups[refs] = groups.get(refs, 0) + 1
        edges += len(block.children)
        if not block.height:
            leaf_memberships += len(refs)

    clauses = [r.requirement.survive if r.requirement else () for r in requests]
    widths = [sum(map(len, items)) for items in clauses]
    restricted = [bool(r.requirement and r.requirement.jurisdictions) for r in requests]
    occurrences = labels = unspecified = restrictions = 0
    for refs, count in groups.items():
        for i in refs:
            occurrences += count * len(clauses[i])
            labels += count * widths[i]
            if not clauses[i]:
                unspecified += count
            if restricted[i]:
                restrictions += count
    if occurrences > max_survival_occurrences:
        raise ValueError('survival occurrence limit')
    if labels > max_survival_labels:
        raise ValueError('survival label limit')

    # Canonicalize only the bounded input (at most 128 x 16 clauses).
    # Hold one union at a time; never expand per-owner or per-scope lists.
    unique = [{tuple(sorted(s)) for s in items} for items in clauses]
    requested_by = rows = emitted = 0
    for refs, count in groups.items():
        merged = set()
        for i in refs:
            requested_by += count * len(unique[i])
            merged.update(unique[i])
        rows += count * len(merged)
        emitted += count * sum(map(len, merged))
    cost = RequirementCost(inv.package_id, requests, scopes, inv.roots, len(inv.blocks), edges,
                           memberships, leaf_memberships, scope_rows, cache_indexes, occurrences,
                           labels, requested_by, rows, emitted, unspecified, restrictions)
    return cost, inv
