# SPDX-License-Identifier: MIT
"""Opt-in, read-only comparison of recorded bounded-writer output histories."""
from dataclasses import dataclass, fields

from .ozmapack import CHUNK, _LAYOUTS, _leaf, _require
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class Limits:
    max_comparisons: int
    max_comparison_bytes: int
    max_new_blocks: int
    max_new_bytes: int


@dataclass(frozen=True)
class Request:
    scope: str  # fingerprint of logical baseline, writer, grants and observation context
    edits: tuple  # distinct positioned edit fingerprints, including input and output
    layouts: tuple
    limits: Limits  # inclusive; reset for every edit


@dataclass(frozen=True)
class Emission:
    key: str
    new: bool  # False for every existing-record comparison, including repeats
    size: int  # raw record bytes, including serialized branches


@dataclass(frozen=True)
class Edit:
    identity: str
    before: str  # physical generation before this single-edit publication
    after: str
    outputs: tuple  # ordered Emission records from the complete reference run


@dataclass(frozen=True)
class Receipt:
    scope: str
    layout: str
    provenance: str  # fingerprint of the layout-specific source and complete recording
    edits: tuple


def _output_cost(outputs: tuple) -> Limits:
    """Count all emissions in one validated edit, including repeats and empty leaves."""
    counts = [0] * len(_AXES)
    for item in outputs:
        axis = 2 if item.new else 0
        counts[axis] += 1
        counts[axis + 1] += item.size
    return Limits(*counts)


@dataclass(frozen=True)
class Row:
    layout: str
    provenance: str
    completed: int  # eligible prefix length
    first_refusal: int | None  # one-based edit number
    emission: int | None  # one-based record within the refused edit
    limit: str | None
    minimum_limits: Limits | None = None  # entire reference history, even after refusal


@dataclass(frozen=True)
class Comparison:
    request: Request
    outcome: str
    rows: tuple = ()
    authority: str = 'none'


_AXES = tuple(f.name for f in fields(Limits))
_EMPTY = _leaf(b'')


def _evaluate(q, receipt, sizes):
    seen = set()
    heads = set()
    previous = None
    refusal = None
    peaks = [0] * len(_AXES)
    for i, edit in enumerate(receipt.edits, 1):
        for value in (edit.identity, edit.before, edit.after):
            _digest(value)
        heads.add(edit.before)
        _require(edit.identity == q.edits[i-1] and edit.after not in heads
                 and (previous is None or previous == edit.before), 'different edit history')
        previous = edit.after
        remaining = [getattr(q.limits, k) for k in _AXES]
        for j, item in enumerate(edit.outputs, 1):
            _require(type(item) is Emission and type(item.new) is bool
                     and type(item.size) is int and 0 <= item.size <= CHUNK, 'invalid emission')
            _digest(item.key)
            _require((item.size == 0) == (item.key == _EMPTY), 'invalid empty record')
            # Content keys fix raw size across histories. Presence depends on
            # the particular package and its own preceding emissions.
            _require(sizes.setdefault(item.key, item.size) == item.size, 'inconsistent record size')
            _require(not item.new or item.key not in seen, 'inconsistent retained record')
            seen.add(item.key)
            if refusal is not None:
                continue  # still validate the entire reference history
            axis = 2 if item.new else 0
            if not remaining[axis] or item.size > remaining[axis+1]:
                field = _AXES[axis if not remaining[axis] else axis+1]
                refusal = (i-1, i, j, field)
            else:
                remaining[axis] -= 1
                remaining[axis+1] -= item.size
        cost = _output_cost(edit.outputs)
        for axis, name in enumerate(_AXES):
            peaks[axis] = max(peaks[axis], getattr(cost, name))
    prefix = refusal or (len(q.edits), None, None, None)
    return Row(receipt.layout, receipt.provenance, *prefix, minimum_limits=Limits(*peaks))


def compare_output_histories(request, receipts, *, confirm):
    """Check 2–3 layouts, 1–128 edits, 4096 outputs per edit and 65536 overall.

    Use complete successful reference histories with one edit per generation,
    retained blocks and no intervening writes. Supply the same logical edits
    for every layout, ordered as requested. Explicit () means no emissions;
    mark missing receipts, edits, traces or individual records with None.
    After envelope checks, incomplete batches skip confirmation and content checks.
    confirm(stage, request, receipts) must independently attest the exact
    immutable batch, origins, order, writer semantics, permissions, source
    eligibility and limits at start and release. IDs alone cannot do so.
    Only output-limit refusals are modeled. No writes, ranking or file bounds.
    """
    _require(callable(confirm), 'invalid request')
    if not _complete_envelope(request, receipts):
        return Comparison(request, 'incomplete')
    if confirm('start', request, receipts) is not True:
        raise PermissionError('unconfirmed output history')
    rows = _evaluate_histories(request, receipts)
    if confirm('release', request, receipts) is not True:
        raise PermissionError('unconfirmed output history')
    return Comparison(request, 'complete' if any(r.first_refusal is None for r in rows) else 'infeasible', rows)


def _complete_envelope(q, receipts):
    """Check structural bounds before either comparator requests confirmation."""
    _require(type(q) is Request and type(q.limits) is Limits, 'invalid request')
    _digest(q.scope)
    _require(type(q.layouts) is tuple and 2 <= len(q.layouts) <= 3
             and all(type(k) is str and k in _LAYOUTS for k in q.layouts)
             and len(set(q.layouts)) == len(q.layouts), 'invalid layouts')
    _require(type(q.edits) is tuple and 1 <= len(q.edits) <= 128, 'invalid workload')
    for key in q.edits:
        _digest(key)
    _require(len(set(q.edits)) == len(q.edits), 'duplicate edit identity')
    for name in _AXES:
        value = getattr(q.limits, name)
        _require(type(value) is int and 0 <= value < 2**63, 'invalid output limit')
    _require(type(receipts) is tuple and len(receipts) <= len(q.layouts), 'invalid receipts')
    missing = len(receipts) != len(q.layouts)
    origins = set()
    total = 0
    for layout, r in zip(q.layouts, receipts):
        if r is None:
            missing = True
            continue
        _require(type(r) is Receipt and type(r.layout) is str and r.layout == layout, 'different layout')
        _digest(r.scope)
        _digest(r.provenance)
        _require(r.scope == q.scope and r.provenance not in origins, 'different scope or reused provenance')
        origins.add(r.provenance)
        _require(type(r.edits) is tuple and len(r.edits) <= len(q.edits), 'invalid history')
        missing |= len(r.edits) < len(q.edits)
        for edit in r.edits:
            if edit is None or (type(edit) is Edit and edit.outputs is None):
                missing = True
                continue
            _require(type(edit) is Edit and type(edit.outputs) is tuple and len(edit.outputs) <= 4096,
                     'invalid output trace')
            total += len(edit.outputs)
            _require(total <= 65536, 'output observation limit')
            missing |= any(item is None for item in edit.outputs)
    return not missing


def _evaluate_histories(q, receipts):
    sizes = {}
    return tuple(_evaluate(q, r, sizes) for r in receipts)
