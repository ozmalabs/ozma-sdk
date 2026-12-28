# SPDX-License-Identifier: MIT
"""Read-only comparison of measured aligned, single-edit publications."""
from dataclasses import dataclass

from .ozmapack import _require
from .ozmapack_disk import ALIGNMENTS, SLOT, _aligned
from .ozmapack_file_growth import CatalogPoint
from .ozmapack_layout import _digest
from .ozmapack_output_comparison import Limits, Receipt, Request, _complete_envelope, _evaluate_histories


@dataclass(frozen=True)
class JointRequest:
    output: Request
    max_file_bytes: int


@dataclass(frozen=True)
class AlignedHistory:
    output: Receipt
    alignment: int
    file_length: int  # includes the initial unpublished suffix
    catalogs: tuple  # initial CatalogPoint followed by one per reference edit


@dataclass(frozen=True)
class JointRow:
    layout: str
    provenance: str
    completed: int
    first_refusal: int | None
    stage: str  # admission, output, extension, catalog or complete
    emission: int | None
    limit: str | None
    charged: Limits  # accepted charges in the refusing edit, or last complete edit
    published_end: int
    file_length: int
    # Full-history minimum cap and peak edit, independent of any refusal.
    minimum_file_bytes: int | None = None
    peak_edit: int | None = None

    @property
    def suffix(self):
        return self.file_length - self.published_end


@dataclass(frozen=True)
class JointComparison:
    request: JointRequest
    outcome: str
    rows: tuple = ()
    authority: str = 'none'

    @property
    def completing_layouts(self) -> tuple[str, ...]:
        """Layouts with a complete row, in original request order.

        Conditional on measured evidence only; no ranking or selection.
        """
        if self.outcome != 'complete':
            return ()
        return tuple(row.layout for row in self.rows if row.stage == 'complete')


def _size(n):
    _require(type(n) is int and 0 <= n < 2**63, 'invalid file bound')
    return n


def _check_files(h, count):
    if h.alignment is not None:
        _require(type(h.alignment) is int and h.alignment in ALIGNMENTS, 'invalid alignment')
    if h.file_length is not None:
        _size(h.file_length)
    if h.catalogs is None:
        return True
    _require(type(h.catalogs) is tuple and len(h.catalogs) <= count+1, 'invalid catalogs')
    missing = h.alignment is None or h.file_length is None or len(h.catalogs) < count+1
    for i, point in enumerate(h.catalogs):
        if point is None:
            missing = True
            continue
        _require(type(point) is CatalogPoint and type(point.serial) is int
                 and 0 <= point.serial < 2**64 and type(point.digest) is bytes
                 and len(point.digest) == 32, 'invalid catalog point')
        _digest(point.head)
        _require(_size(point.start) >= 2*SLOT and (h.alignment is None or point.start % h.alignment == 0)
                 and _size(point.length) > 0 and point.start + point.length < 2**63,
                 'invalid catalog geometry')
        if i == 0 and h.file_length is not None:
            _require(point.start + point.length <= h.file_length, 'short initial file')
        elif i and h.catalogs[i-1] is not None:
            _require(point.serial == h.catalogs[i-1].serial+1, 'nonconsecutive catalogs')
    return missing


def _join(h, output, cap):
    initial = h.catalogs[0]
    _require(initial.head == h.output.edits[0].before, 'different initial head')
    published = initial.start + initial.length
    length = h.file_length
    # Full-history peak: catalog ends strictly increase, so only the initial
    # file length and the last catalog end can attain the maximum.
    last_end = h.catalogs[-1].start + h.catalogs[-1].length
    minimum_file_bytes = max(length, last_end)
    peak_edit = 0 if length >= last_end else len(h.catalogs) - 1
    refusal = None

    def row(stage, emission=None):
        done = stage == 'complete'
        limit = output.limit if stage == 'output' else 'max_file_bytes'
        return JointRow(output.layout, output.provenance, i if done else i-1,
                        None if done else i, stage, emission, None if done else limit,
                        Limits(*paid), published, length,
                        minimum_file_bytes, peak_edit)

    for i, (edit, catalog) in enumerate(zip(h.output.edits, h.catalogs[1:]), 1):
        _require(catalog.head == edit.after, 'different catalog head')
        paid = [0] * 4
        cursor = published
        if refusal is None:
            if length > cap:
                refusal = row('admission')
            else:
                length = published
        for j, item in enumerate(edit.outputs, 1):
            if refusal is None:
                if (i, j) == (output.first_refusal, output.emission):
                    refusal = row('output', j)
                else:
                    axis = 2 if item.new else 0
                    paid[axis] += 1
                    paid[axis+1] += item.size
            # Validate the whole successful reference, even beyond a refusal.
            if item.new:
                cursor = _aligned(cursor, h.alignment) + item.size
                if refusal is None and item.size:
                    if cursor > cap:
                        refusal = row('extension', j)
                    else:
                        length = cursor
        _require(catalog.start == _aligned(cursor, h.alignment), 'different catalog placement')
        end = catalog.start + catalog.length
        if refusal is None and end > cap:
            refusal = row('catalog')
        published = length = end
    return refusal or row('complete')


def compare_aligned_outputs(request, histories, *, confirm):
    """Compare complete successful aligned histories without selecting or writing.

    Supply an ordered tuple of AlignedHistory, one per requested layout. Mark
    unknown histories, receipts, edits, emissions or catalog points with None;
    only trailing histories, edits or catalogs can be omitted by shortening
    their tuple. Initial length includes any unpublished tail.
    One local bounded edit per publication, retained blocks, no imports or
    intervening writes. Other writer checks and I/O must succeed independently.

    confirm(stage, request, histories) must independently attest the exact
    immutable batch at start and release, including limits, source eligibility,
    permissions, emission order, alignment, initial length and measured catalog
    headers/digests. Serial continuity alone cannot establish these facts.
    No authority, reservation, file access or prediction of unmeasured growth.
    """
    _require(type(request) is JointRequest and type(request.output) is Request
             and callable(confirm), 'invalid joint request')
    cap = _size(request.max_file_bytes)
    q = request.output
    _require(type(q.edits) is tuple and len(q.edits) <= 128 and type(histories) is tuple
             and len(histories) <= 3, 'invalid joint batch')
    missing = False
    for h in histories:
        if h is not None:
            _require(type(h) is AlignedHistory, 'invalid aligned history')
            missing |= _check_files(h, len(q.edits))
    receipts = tuple(None if h is None else h.output for h in histories)

    if not _complete_envelope(q, receipts) or missing:
        return JointComparison(request, 'incomplete')
    if confirm('start', request, histories) is not True:
        raise PermissionError('unconfirmed aligned history')
    outputs = _evaluate_histories(q, receipts)
    rows = tuple(_join(h, row, cap) for h, row in zip(histories, outputs))
    outcome = 'complete' if any(r.first_refusal is None for r in rows) else 'infeasible'
    if confirm('release', request, histories) is not True:
        raise PermissionError('unconfirmed aligned history')
    return JointComparison(request, outcome, rows)
