# SPDX-License-Identifier: MIT
"""Opt-in publication of a single bounded edit with its ordered output records."""
from dataclasses import dataclass, fields
from hashlib import sha256

from .ozmapack import Package, _LAYOUTS, _hash, _id, _require
from .ozmapack_dependencies import Pin
from .ozmapack_layout import _digest
from .ozmapack_output_comparison import Emission, Limits


@dataclass(frozen=True)
class TraceRequest:
    package: str
    pin: Pin
    layout: str
    operation: str  # append, sparse_write, punch or truncate
    operands: tuple  # (bytes,), (offset, bytes), (offset, length) or (size,)
    limits: Limits
    max_edges: int
    max_leaf_bytes: int
    max_nodes: int | None = None  # required for sparse operations only
    max_rebuild_edges: int | None = None


@dataclass(frozen=True)
class PublishedTrace:
    package: str
    before: Pin
    after: Pin
    layout: str
    operation: str
    fingerprint: str  # physical request and ceilings, not an attested logical edit ID
    outputs: tuple
    authority: str = 'none'

    @property
    def output_cost(self) -> Limits:
        """Measured comparison and new-record counts and raw bytes for this edit."""
        comparisons = comparison_bytes = new_blocks = new_bytes = 0
        for emission in self.outputs:
            if emission.new:
                new_blocks += 1
                new_bytes += emission.size
            else:
                comparisons += 1
                comparison_bytes += emission.size
        return Limits(comparisons, comparison_bytes, new_blocks, new_bytes)


class _Recorder:
    def __init__(self, capacity):
        self.capacity = capacity
        self.rows = []
        self.state = 'unused'

    def bind(self, workspace, charge, charge_new):
        if self.state != 'unused':
            self.state = 'failed'
            raise ValueError('multiple traced edits')
        self.state = 'ready'

        def store(data, children=None):
            _require(self.state == 'ready', 'invalid trace state')
            self.state = 'failed'  # remains terminal if any step raises
            _require(len(self.rows) < self.capacity, 'output trace limit')
            charges = []

            def hit(size):
                charge(size)
                charges.append((False, size))

            def miss(size):
                charge_new(size)
                charges.append((True, size))

            pair = workspace._store(data, children, charge=hit, charge_new=miss)
            _require(len(charges) == 1, 'missing or repeated output charge')
            self.rows.append(Emission(pair[0], *charges[0]))
            self.state = 'ready'
            return pair

        return store


def _count(n):
    return type(n) is int and 0 <= n < 2**63


def _validate(q, capacity, file_limit):
    _require(type(q) is TraceRequest and type(q.pin) is Pin and type(q.limits) is Limits,
             'invalid trace request')
    _id(q.package)
    _id(q.pin.resource)
    _id(q.pin.representation)
    _digest(q.pin.generation)
    _digest(q.pin.revision)
    _require(type(q.layout) is str and q.layout in _LAYOUTS and type(q.operation) is str
             and q.operation in ('append', 'sparse_write', 'punch', 'truncate'), 'invalid traced operation')
    _require(_count(capacity) and capacity <= 4096 and (file_limit is None or _count(file_limit)),
             'invalid trace ceiling')
    output = {f.name: getattr(q.limits, f.name) for f in fields(Limits)}
    _require(all(_count(n) for n in output.values()) and _count(q.max_edges) and _count(q.max_leaf_bytes),
             'invalid edit ceiling')
    args = q.operands
    _require(type(args) is tuple and len(args) == (1 if q.operation in ('append', 'truncate') else 2),
             'invalid operands')
    if q.operation in ('append', 'sparse_write'):
        _require(type(args[-1]) is bytes and 0 < len(args[-1]) <= 8 << 20, 'invalid edit data')
    if q.operation != 'append':
        _require(_count(args[0]) and _count(q.max_nodes) and q.max_nodes <= 32768
                 and q.max_edges <= 262144 and _count(q.max_rebuild_edges), 'invalid sparse request')
        if q.operation == 'punch':
            _require(_count(args[1]) and args[1] > 0, 'invalid punch length')
    else:
        _require(q.max_nodes is None and q.max_rebuild_edges is None, 'unexpected append ceiling')
    operands = [[len(x), sha256(x).hexdigest()] if type(x) is bytes else x for x in args]
    fingerprint = _hash(['output-trace-v1', q.package, q.pin.generation, q.pin.resource,
                         q.pin.representation, q.pin.revision, q.layout, q.operation, operands,
                         q.max_nodes, q.max_edges, q.max_rebuild_edges, q.max_leaf_bytes,
                         output, capacity, file_limit])
    return output, fingerprint


def publish_traced_edit(pack, request, *, max_emissions, max_file_bytes=None):
    """Publish one real edit on a trusted, idle, exclusively held local package.

    All four output ceilings and applicable source ceilings are required.
    max_emissions (0..4096) bounds the private trace; overflow aborts the edit.
    No caller callbacks or partial results. Only normal workspace exit returns
    a trace. On publication failure reopen and check the head before retrying:
    an exception does not prove rollback. Independently verify equivalence,
    approval and provenance before using outputs in a comparison.
    """
    q = request
    output, fingerprint = _validate(q, max_emissions, max_file_bytes)
    _require(type(pack) is Package and pack.writable and not pack.db.in_transaction
             and pack.blocks is None and (pack.volume is None or pack.volume.provider is None)
             and pack.id == q.package, 'expected idle local package')
    pin = q.pin
    recorder = _Recorder(max_emissions)
    try:
        with pack.workspace(expected=pin.generation, max_file_bytes=max_file_bytes) as w:
            _require(pack.id == q.package and pack.resolve(pin.resource, pin.representation).revision == pin.revision,
                     'different trace binding')
            w._output_recorder = recorder
            try:
                options = dict(rep=pin.representation, expected=pin.revision, max_edges=q.max_edges,
                               max_leaf_bytes=q.max_leaf_bytes, **output)
                if q.operation == 'append':
                    revision = w.bounded_append(pin.resource, *q.operands, layout=q.layout, **options)
                else:
                    write = getattr(w, q.layout + '_' + q.operation)
                    revision = write(pin.resource, *q.operands, max_nodes=q.max_nodes,
                                     max_rebuild_edges=q.max_rebuild_edges, **options)
                pair = pin.resource, pin.representation
                _require(recorder.state == 'ready' and tuple(w.pending) == (pair,)
                         and w.pending[pair][:2] == (pin.revision, revision), 'incomplete output trace')
                outputs = tuple(recorder.rows)
            finally:
                del w._output_recorder
        after = Pin(w.generation, pin.resource, pin.representation, revision)
        return PublishedTrace(q.package, pin, after, q.layout, q.operation, fingerprint, outputs)
    finally:
        recorder.state = 'closed'
        recorder.rows.clear()
