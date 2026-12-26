# SPDX-License-Identifier: MIT
"""Read-only, caller-attested measurements against one bounded catalog snapshot."""
from dataclasses import dataclass, fields

from .ozmapack import CHUNK, _LAYOUTS, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_layout_comparison import LayoutComparison, compare_layouts


@dataclass(frozen=True)
class Source:
    package_id: str
    head: str
    pin: Pin
    root: str


@dataclass(frozen=True)
class Snapshot:
    source: Source
    comparison: LayoutComparison | None
    reason: str | None


@dataclass(frozen=True)
class Workload:
    source: Source
    trace: str       # ordered edits, reads, protocol, cold start and counting conventions
    permissions: str # common permission semantics, including reference restrictions
    capacity: int
    requests: int
    logical_bytes: int


@dataclass(frozen=True)
class Pair:
    layout: str
    target_root: str  # canonical conversion, before edits
    read_root: str    # measured binding, after edits
    cache: str        # configuration, admission, quotas and claims
    protection: str   # plans, routes, availability and grant mapping


@dataclass(frozen=True)
class Observation:
    workload: Workload
    pair: Pair
    complete: bool
    verified_requests: int
    verified_bytes: int
    leaf_demands: int
    hits: int
    scan_calls: int
    provider_calls: int
    provider_bytes: int
    piece_attempts: int
    unavailable: int
    requested_piece_bytes: int
    piece_bytes: int
    peak_bytes: int
    edit_bytes: int


@dataclass(frozen=True)
class Costs:
    """Also the complete set of inclusive caller ceilings. All fields required."""
    conversion_bytes: int
    new_bytes: int
    edit_bytes: int
    retained_bytes: int
    scan_calls: int
    provider_calls: int
    provider_bytes: int
    piece_attempts: int
    requested_piece_bytes: int
    piece_bytes: int
    peak_bytes: int


@dataclass(frozen=True)
class Row:
    observation: Observation
    costs: Costs
    excluded_by: tuple


@dataclass(frozen=True)
class Result:
    workload: Workload
    objective: str
    ceilings: Costs
    outcome: str
    reason: str | None
    rows: tuple
    minima: tuple
    authority: str = 'none'


def _count(n):
    _require(type(n) is int and 0 <= n < 2**63, 'invalid count')


def _source(s):
    _require(type(s) is Source and type(s.package_id) is str and type(s.pin) is Pin and
             all(type(x) is str and len(x) <= 4096 for x in (s.pin.resource, s.pin.representation)), 'invalid source')
    for value in (s.head, s.root, s.pin.generation, s.pin.revision):
        _digest(value)
    _require(s.pin.generation == s.head, 'stale source')


def measure_layouts(pack, source, *, layouts, max_bytes, max_blocks, max_operations):
    """Call exactly once per stable catalog. No automatic retry on budget exhaustion."""
    _source(source)
    try:
        report = compare_layouts(pack, source.package_id, source.pin, expected_head=source.head,
                                 layouts=layouts, max_bytes=max_bytes, max_blocks=max_blocks,
                                 max_operations=max_operations)
    except ValueError as exc:
        if str(exc) not in ('comparison byte limit', 'estimate block limit', 'estimate operation limit'):
            raise
        return Snapshot(source, None, str(exc))
    _require(report.source_root == source.root, 'source root mismatch')
    return Snapshot(source, report, None)


def _scope(w):
    _require(type(w) is Workload, 'invalid workload')
    _source(w.source)
    _digest(w.trace)
    _digest(w.permissions)
    for n in (w.capacity, w.requests, w.logical_bytes):
        _count(n)
    _require(0 < w.requests <= w.logical_bytes, 'expected positive ranges')


def _pair(pair):
    _require(type(pair) is Pair and type(pair.layout) is str and pair.layout in _LAYOUTS, 'invalid pair')
    for value in (pair.target_root, pair.read_root, pair.cache, pair.protection):
        _digest(value)


def _observation(o, w):
    _require(type(o) is Observation and type(o.complete) is bool, 'invalid observation')
    _scope(o.workload)
    _pair(o.pair)
    _require(o.workload == w, 'unmatched workload')
    for field in fields(Observation)[3:]:
        _count(getattr(o, field.name))
    _require(o.verified_requests <= w.requests and o.verified_bytes <= w.logical_bytes and
             o.peak_bytes <= w.capacity, 'invalid coverage or occupancy')
    if not o.complete:
        return
    _require(o.verified_requests == w.requests and o.verified_bytes == w.logical_bytes and
             w.requests <= o.leaf_demands <= w.logical_bytes and
             o.hits + o.provider_calls == o.leaf_demands and o.scan_calls <= o.provider_calls,
             'inconsistent verified reads')
    # Positive, cold, entirely external leaf reads through the bounded piece reader.
    # Every other cold provider call contributes at least one byte.
    largest = min(CHUNK, o.provider_bytes - o.provider_calls + 1)
    _require(0 < o.provider_calls <= o.provider_bytes <= CHUNK * o.provider_calls and
             o.peak_bytes <= o.provider_bytes and (not o.hits or o.peak_bytes > 0) and
             o.provider_bytes + min(largest, o.peak_bytes) * o.hits >= o.verified_bytes,
             'inconsistent provider traffic')
    returned = o.piece_attempts - o.unavailable
    # One response per call fits its own leaf; retries and XOR pieces fit the largest.
    upper = o.provider_bytes + (returned - o.provider_calls) * largest
    _require(o.provider_calls <= returned <= o.piece_attempts <= 32 * o.provider_calls and
             o.requested_piece_bytes <= 32 * o.provider_bytes and
             max(o.provider_bytes, returned) <= o.piece_bytes <= upper and
             o.unavailable <= o.requested_piece_bytes - o.piece_bytes <= largest * o.unavailable,
             'inconsistent piece traffic')


def compare_pairs(snapshot, workload, *, candidates, observations, objective, ceilings):
    """Pure evaluation. Use the snapshot returned by measure_layouts, never a live authority."""
    _scope(workload)
    _require(type(snapshot) is Snapshot and snapshot.source == workload.source, 'snapshot mismatch')
    _source(snapshot.source)
    names = tuple(f.name for f in fields(Costs))
    _require(type(objective) is str and objective in names and type(ceilings) is Costs, 'invalid goal')
    for name in names:
        _count(getattr(ceilings, name))
    _require(type(candidates) in (list, tuple) and 1 <= len(candidates) <= 128 and
             type(observations) in (list, tuple) and len(observations) <= len(candidates), 'invalid evidence size')
    pairs = tuple(candidates)
    for pair in pairs:
        _pair(pair)
    declared = set(pairs)
    _require(len(declared) == len(pairs), 'duplicate pair')
    roots = {}
    for pair in pairs:
        binding = pair.target_root, pair.read_root
        _require(roots.setdefault(pair.layout, binding) == binding, 'different layout bindings')
    supplied = {}
    for o in tuple(observations):
        _observation(o, workload)
        _require(o.pair in declared and o.pair not in supplied, 'unexpected or duplicate measurement')
        supplied[o.pair] = o

    def insufficient(reason):
        return Result(workload, objective, ceilings, 'insufficient_evidence', reason, (), ())

    report = snapshot.comparison
    if report is None:
        return insufficient(snapshot.reason)
    _require(type(report) is LayoutComparison and
             Source(report.package_id, report.catalog_head, report.pin, report.source_root) == workload.source,
             'comparison mismatch')
    estimates = {opt.estimate.layout: opt.estimate for opt in report.options}
    for pair in pairs:
        _require(pair.layout in estimates and estimates[pair.layout].root == pair.target_root,
                 'unmeasured layout or wrong conversion root')
    if len(supplied) != len(pairs) or not all(o.complete for o in supplied.values()):
        return insufficient('missing or incomplete observation')
    rows = []
    edits = {}
    for pair in pairs:
        o = supplied[pair]
        e = estimates[pair.layout]
        signature = pair.read_root, o.edit_bytes
        _require(edits.setdefault(pair.layout, signature) == signature, 'different edit histories')
        c = Costs(0 if e.unchanged else e.logical_bytes, e.new_bytes, o.edit_bytes, e.new_bytes + o.edit_bytes,
                  o.scan_calls, o.provider_calls, o.provider_bytes, o.piece_attempts,
                  o.requested_piece_bytes, o.piece_bytes, o.peak_bytes)
        _count(c.retained_bytes)
        rows.append(Row(o, c, tuple(n for n in names if getattr(c, n) > getattr(ceilings, n))))
    eligible = [r for r in rows if not r.excluded_by]
    best = min((getattr(r.costs, objective) for r in eligible), default=None)
    minima = tuple(r.observation.pair for r in eligible if getattr(r.costs, objective) == best)
    outcome = 'infeasible' if not minima else 'tied' if len(minima) > 1 else 'unique'
    return Result(workload, objective, ceilings, outcome, None, tuple(rows), minima)
