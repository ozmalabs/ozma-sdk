# SPDX-License-Identifier: MIT
"""Bounded source-backed readback for one explicit local pin selection."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack import CHUNK
from .ozmapack_batch_readback import BatchReadback, PieceCheck
from .ozmapack_plan_coverage import PlanCoverage, exact_plan_coverage_large, plan_coverage, plan_coverage_large
from .ozmapack_reader import Unavailable, _label
from .ozmapack_source_readback import check_staged_from_source


@dataclass(frozen=True)
class PlanScrub:
    coverage: PlanCoverage
    leaves: Mapping[str, BatchReadback]
    originals: Mapping[str, str]
    max_reads: int
    max_bytes: int
    original_reads: int
    target_reads: int
    original_bytes: int
    target_bytes: int
    limit_hit: str | None
    authority: str = 'none'

    @property
    def unchecked(self):
        """Target locations for which no read was attempted."""
        return tuple(c.location for leaf in self.leaves.values() for c in leaf.checks if not c.target_reads)

    @property
    def unconfirmed(self):
        """Every location lacking a match, including attempted but inconclusive reads."""
        return tuple(c.location for leaf in self.leaves.values() for c in leaf.checks if c.outcome != 'matched')

    @property
    def partial(self):
        """At least one target was attempted and at least one was skipped."""
        return self.target_reads > 0 and bool(self.unchecked)

    @property
    def all_matched(self):
        """Only the supplied leaf plans, at their individual observation times."""
        return (self.coverage.exact and self.limit_hit is None and bool(self.leaves)
                and self.leaves.keys() == self.coverage.leaves.keys()
                and all(row.all_matched for row in self.leaves.values()))


def scrub_plans(pack, expected_package, pins, entries, *, scope, stages, authorize,
                original, authorize_target, readback, max_reads, max_bytes, max_blocks=8192):
    """Check exact plans once per selected digest, in dependency traversal order.

    The caller authorizes the stable local inventory separately. max_blocks
    bounds that traversal. max_reads and max_bytes charge attempted external
    reads and requested payload lengths, including misses. stages maps unique
    location IDs to distinct expected attempt IDs. original(key, size) must
    supply independent leaf bytes. Use fresh, uncached callbacks throughout.
    """
    return _scrub(pack, expected_package, pins, entries, scope, stages, authorize, original,
                  authorize_target, readback, max_reads, max_bytes, max_blocks, None)


def scrub_plans_large(pack, expected_package, pins, entries, *, scope, stages, authorize,
                      original, authorize_target, readback, max_reads, max_bytes,
                      max_blocks, max_edges, max_memberships):
    """Use one exact large coverage selection with explicit inventory and external budgets.

    Same independent source, live grants, attempt identity and read-only
    evidence semantics as scrub_plans. Local inventory reads are separate.
    """
    return _scrub(pack, expected_package, pins, entries, scope, stages, authorize, original,
                  authorize_target, readback, max_reads, max_bytes, max_blocks,
                  (max_edges, max_memberships))


def scrub_exact_plans_large(pack, expected_package, pins, entries, *, scope, stages, authorize,
                            original, authorize_target, readback, max_reads, max_bytes,
                            max_blocks, max_edges, max_memberships, max_entries, max_locations,
                            max_piece_bytes) -> PlanScrub:
    """Scrub 8193–32768 input declarations with explicit budgets and exact coverage.

    Use scrub_plans' independent originals, live grants and fresh readbacks.
    The 73728-read ceiling includes originals. Even a valid declaration set
    may exceed it. Check all_matched; unchecked targets are not confirmed.
    """
    return _scrub(pack, expected_package, pins, entries, scope, stages, authorize, original,
                  authorize_target, readback, max_reads, max_bytes, max_blocks,
                  (max_edges, max_memberships), (max_entries, max_locations, max_piece_bytes))


def scrub_plans_maximum(pack, expected_package, pins, entries, *, scope, stages, authorize,
                        original, authorize_target, readback, max_reads, max_bytes,
                        max_blocks, max_edges, max_memberships, max_entries, max_locations,
                        max_piece_bytes) -> PlanScrub:
    """Opt into up to 97794 reads and 97794 * CHUNK requested bytes.

    Same exact large selection, independent sources and partial results as
    scrub_exact_plans_large. Keep grants stable; attempted grants are also
    rechecked before returning. Callers bound callback costs separately.
    """
    return _scrub(pack, expected_package, pins, entries, scope, stages, authorize, original,
                  authorize_target, readback, max_reads, max_bytes, max_blocks,
                  (max_edges, max_memberships), (max_entries, max_locations, max_piece_bytes),
                  maximum=True)


def _scrub(pack, expected_package, pins, entries, scope, stages, authorize, original,
           authorize_target, readback, max_reads, max_bytes, max_blocks, large_limits, plan_limits=None,
           *, maximum=False):
    # At most 128 roots + 64 child slots per branch. Filling 32768 blocks
    # needs at least 510 branches, leaving 32258 originals plus 65536 slots.
    ceiling = 97794 if maximum else 73728
    if (type(max_reads) is not int or not 0 <= max_reads <= ceiling
            or type(max_bytes) is not int or not 0 <= max_bytes <= ceiling * CHUNK):
        raise ValueError('invalid scrub limits')
    if not all(callable(fn) for fn in (authorize, original, authorize_target, readback)):
        raise TypeError('expected scrub callbacks')
    if original is readback:
        raise ValueError('separate source and target readers required')
    lower, upper = (0, 8192) if plan_limits is None else (8193, 32768)
    if type(entries) not in (list, tuple) or not lower <= len(entries) <= upper:
        raise ValueError('invalid plan entries')
    entries = tuple(entries)
    if plan_limits is not None:
        max_entries, max_locations, max_piece_bytes = plan_limits
        max_edges, max_memberships = large_limits
        coverage = exact_plan_coverage_large(pack, expected_package, pins, entries, scope=scope,
            max_entries=max_entries, max_locations=max_locations, max_piece_bytes=max_piece_bytes,
            max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships)
    elif large_limits is None:
        coverage = plan_coverage(pack, expected_package, pins, entries, scope=scope, max_blocks=max_blocks)
    else:
        max_edges, max_memberships = large_limits
        coverage = plan_coverage_large(pack, expected_package, pins, entries, scope=scope,
                                       max_blocks=max_blocks, max_edges=max_edges,
                                       max_memberships=max_memberships)
    if not coverage.exact:
        raise ValueError('exact plan coverage required')
    if type(stages) is not dict or len(stages) > 65536:
        raise ValueError('invalid stages')
    stages = stages.copy()
    for loc, stage in stages.items():
        _label(loc)
        _label(stage)
    if len(set(stages.values())) != len(stages):
        raise ValueError('duplicate stage ID')

    work = {}
    locations = set()
    for key in coverage.leaves:
        plan = entries[coverage.plan_entries[key][0]][1]
        sizes = dict.fromkeys(plan.copies, plan.length)
        for group in plan.groups:
            sizes.update(dict.fromkeys(group.slots, (plan.length + 1) // 2))
        work[key] = plan, sizes
        locations.update(sizes)
    if not stages.keys() <= locations:
        raise ValueError('unknown stage location')

    def require_access(key):
        if authorize(key) is not True:
            raise PermissionError('original access denied')

    results, originals = {}, {}
    source_count = target_count = source_bytes = target_bytes = 0
    limit = None
    for key, (plan, sizes) in work.items():
        active = {loc: stages[loc] for loc in sizes if loc in stages}
        # Reserve the original and a prefix of staged slots. Never fetch an
        # original if even the first comparison cannot fit. Stop at first gap.
        count, cost = 0, plan.length
        if limit is None:
            for loc in active:
                if source_count + target_count + count + 2 > max_reads:
                    limit = 'reads'
                    break
                if source_bytes + target_bytes + cost + sizes[loc] > max_bytes:
                    limit = 'bytes'
                    break
                count += 1
                cost += sizes[loc]
        outcome = 'total_limit'
        if count:
            require_access(key)
            source_count += 1
            source_bytes += plan.length
            try:
                data = original(key, plan.length)
            except Unavailable:
                require_access(key)
                outcome = 'source_unavailable'
                # No targets consumed: recalculate the next leaf's allowance.
                limit = None
            else:
                require_access(key)
                batch = check_staged_from_source(key, data, plan=plan, stages=active,
                    authorize=authorize, authorize_target=authorize_target, readback=readback,
                    max_total_reads=count)
                results[key] = batch
                originals[key] = 'verified'
                target_count += sum(row.target_reads for row in batch.checks)
                target_bytes += sum(sizes[row.location] * row.target_reads for row in batch.checks)
                continue
        originals[key] = outcome if active else 'missing_stage'
        rows = tuple(PieceCheck(loc, stages.get(loc), outcome if loc in active else 'missing_stage', 0, 0)
                     for loc in sizes)
        results[key] = BatchReadback(key, plan, rows)
    if maximum:
        for key, batch in results.items():
            if originals[key] in ('verified', 'source_unavailable'):
                require_access(key)
            for check in batch.checks:
                if check.target_reads and authorize_target(key, check.location, check.stage) is not True:
                    raise PermissionError('scrub observation revoked')
    return PlanScrub(coverage, MappingProxyType(results), MappingProxyType(originals),
                     max_reads, max_bytes, source_count, target_count, source_bytes, target_bytes, limit)
