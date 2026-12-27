# SPDX-License-Identifier: MIT
"""Compare one observed fill-plus-warm horizon on caller-attested receipts."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Request:
    workload: str
    alignment: int
    phases: tuple  # ordered phase fingerprints, including position and demand
    schedules: tuple  # ordered fingerprints of layout/cache/grant declarations
    warm: int
    max_file: int
    max_retained: int


@dataclass(frozen=True)
class Pass:
    index: int  # -1 uncached control, 0 fill, 1..warm on the same handle
    calls: int
    bytes: int
    errors: int
    complete: bool
    trial: str  # phase-specific paired cold/cache trial fingerprint
    hits: int


@dataclass(frozen=True)
class Phase:
    identity: str
    passes: tuple
    conversion_reads: int
    conversion_payload: int
    edit_payload: int
    retained: int
    protection: int
    file_length: int
    checkpoint: str
    trial: str


@dataclass(frozen=True)
class Receipt:
    workload: str
    alignment: int
    schedule: str
    warm: int
    base_retained: int
    phases: tuple


@dataclass(frozen=True)
class Row:
    schedule: str
    cold_calls: int
    cold_bytes: int
    fill_calls: int
    fill_bytes: int
    provider_calls: int
    provider_bytes: int
    conversion_reads: int
    conversion_payload: int
    edit_payload: int
    protection: int
    retained: int
    file_length: int
    excluded_by: tuple

    @property
    def axes(self):
        return (self.provider_calls, self.provider_bytes, self.conversion_reads,
                self.conversion_payload, self.edit_payload, self.protection, self.retained)


@dataclass(frozen=True)
class Comparison:
    outcome: str
    rows: tuple = ()
    frontier: tuple = ()
    ties: tuple = ()
    authority: str = 'none'


def _require(condition):
    if not condition:
        raise ValueError('invalid or mismatched schedule evidence')


def _number(*values):
    _require(all(type(x) is int and 0 <= x < 2**63 for x in values))


def _id(x):
    _require(type(x) is str and len(x) == 64 and all(c in '0123456789abcdef' for c in x))


def _row(q, receipt):
    phases = receipt.phases
    _require(type(phases) is tuple and len(phases) <= len(q.phases))
    retained = receipt.base_retained
    _number(retained)
    length = protection = 0
    missing = len(phases) != len(q.phases)
    seen = set()
    for identity, phase in zip(q.phases, phases):
        if phase is None:
            return None
        _require(type(phase) is Phase and type(phase.passes) is tuple)
        _id(phase.identity)
        _id(phase.trial)
        _require(phase.trial not in seen)
        seen.add(phase.trial)
        _require(phase.identity == identity and len(phase.passes) <= q.warm + 2)
        _number(phase.conversion_reads, phase.conversion_payload, phase.edit_payload,
                phase.retained, phase.protection, phase.file_length)
        retained += phase.conversion_payload + phase.edit_payload
        _require(phase.retained == retained and phase.file_length >= max(length, retained, 1)
                 and phase.protection >= protection and (not retained or phase.protection > 0))
        length, protection = phase.file_length, phase.protection
        if phase.checkpoint is None:
            missing = True
        else:
            _id(phase.checkpoint)
        missing |= len(phase.passes) != q.warm + 2
        for i, obs in enumerate(phase.passes, -1):
            if obs is None:
                missing = True
                continue
            _require(type(obs) is Pass and type(obs.index) is int and obs.index == i
                     and type(obs.complete) is bool)
            _id(obs.trial)
            _require(obs.trial == phase.trial)
            _number(obs.calls, obs.bytes, obs.errors, obs.hits)
            missing |= not obs.complete or obs.errors != 0
            if obs.complete and not obs.errors:
                _require(obs.calls <= obs.bytes <= 65536 * obs.calls)
                cold = phase.passes[0]
                if i == -1:
                    _require(obs.hits == 0)
                elif cold is not None and cold.complete and not cold.errors:
                    # Each hit replaces one identical whole-leaf fetch.
                    saved = cold.bytes - obs.bytes
                    _require(obs.calls + obs.hits == cold.calls
                             and obs.hits <= saved <= 65536 * obs.hits)
    if missing:
        return None
    cold, fill = ([p.passes[i] for p in phases] for i in (0, 1))
    cached = [x for p in phases for x in p.passes[1:]]
    excluded = tuple(k for k, n, limit in (('retained', retained, q.max_retained),
                     ('file_length', length, q.max_file)) if n > limit)
    totals = tuple(sum(getattr(x, k) for x in group) for group in (cold, fill, cached)
                   for k in ('calls', 'bytes'))
    costs = tuple(sum(getattr(p, k) for p in phases) for k in
                  ('conversion_reads', 'conversion_payload', 'edit_payload'))
    _number(*totals, *costs)
    return Row(receipt.schedule, *totals, *costs, protection, retained, length, excluded)


def compare_schedule_prefixes(request, receipts, *, confirm):
    """Require fresh literal approval of the exact request and receipt before and after.

    Trusted caller binds the complete trace, handle continuity, checkpoints, counters,
    historical access and grants. No execution, provenance inference or extrapolation.
    """
    q = request
    _require(type(q) is Request and callable(confirm) and type(receipts) is tuple)
    _id(q.workload)
    _number(q.alignment, q.warm, q.max_file, q.max_retained)
    _require(q.alignment in (4096, 65536) and q.warm <= 8)
    for group in (q.phases, q.schedules):
        _require(type(group) is tuple and 1 <= len(group) <= 32)
        for key in group:
            _id(key)
        _require(len(set(group)) == len(group))
    _require(len(receipts) <= len(q.schedules))
    if len(receipts) < len(q.schedules) or any(r is None for r in receipts):
        return Comparison('incomplete')
    for key, r in zip(q.schedules, receipts):
        _require(type(r) is Receipt)
        _id(r.workload)
        _id(r.schedule)
        _number(r.alignment, r.warm, r.base_retained)
        _require((r.workload, r.alignment, r.warm, r.schedule, r.base_retained) ==
                 (q.workload, q.alignment, q.warm, key, receipts[0].base_retained))

    def attest():
        for r in receipts:
            if confirm(q, r) is not True:
                raise PermissionError('unconfirmed schedule or grants')

    attest()
    rows = tuple(_row(q, r) for r in receipts)
    if None in rows:
        return Comparison('incomplete')
    eligible = [r for r in rows if not r.excluded_by]
    frontier = tuple(r for r in eligible if not any(
        s.axes != r.axes and all(a <= b for a, b in zip(s.axes, r.axes)) for s in eligible))
    groups = {}
    for r in frontier:
        groups.setdefault(r.axes, []).append(r)
    attest()
    return Comparison('complete' if eligible else 'infeasible', rows, frontier,
                      tuple(tuple(g) for g in groups.values() if len(g) > 1))
