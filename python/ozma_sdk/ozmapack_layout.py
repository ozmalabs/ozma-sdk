# SPDX-License-Identifier: MIT
"""Optional branch inspection and checked append for plain OzmaPack bindings."""

from dataclasses import dataclass

from .ozmapack import CHUNK, FANOUT, GROUP_LEAF, PAGE, _LAYOUTS, _id, _require
from .ozmapack_dependencies import Pin


@dataclass(frozen=True)
class LayoutCheck:
    package_id: str
    pin: Pin
    root: str
    logical_bytes: int
    height: int
    compatible: tuple  # stock tree shapes, never writer provenance
    nodes: int  # distinct digests, including referenced leaves
    branches: int
    edges: int  # child slots, once per distinct branch


def _digest(value):
    _require(type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value),
             'invalid digest')


def check_layout(pack, expected_package, pin, *, max_nodes=8192, max_edges=65536):
    """Check SDK tree geometries without reading leaf bytes or following providers.

    Requires a trusted, stable local catalog. An empty result tuple means no
    shape fits. Invalid structure, stale bindings and exhausted limits raise.
    """
    return _check_layout(pack, expected_package, pin, max_nodes, max_edges, 8192, 65536)


def check_layout_large(pack, expected_package, pin, *, max_nodes, max_edges):
    """Inspect a committed local tree with explicit limits up to 32768 nodes and 262144 slots."""
    return _check_layout(pack, expected_package, pin, max_nodes, max_edges, 32768, 262144)


def _check_layout(pack, expected_package, pin, max_nodes, max_edges, node_cap, edge_cap):
    _require(type(expected_package) is str and expected_package == pack.id, 'wrong package')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _digest(pin.revision)
    for label in (pin.resource, pin.representation):
        _require(type(label) is str and len(label) <= 4096, 'invalid binding')
        _id(label)
    for limit, cap in ((max_nodes, node_cap), (max_edges, edge_cap)):
        _require(type(limit) is int and 0 <= limit <= cap, 'invalid layout limit')
    _require(not pack.db.in_transaction and pack.blocks is None
             and (pack.volume is None or pack.volume.provider is None), 'committed local package required')
    r = pack.resolve(pin.resource, pin.representation, at=pin.generation)
    _require(r.revision == pin.revision, 'revision mismatch')
    _require(r.kind == 'bytes', 'layout check requires plain bytes')
    _require(r.size < 2**63, 'invalid logical size')

    result = _inspect_tree(pack, r, max_nodes, max_edges)
    return LayoutCheck(pack.id, pin, r.root, r.size, r.height, *result)


def _inspect_tree(pack, r, max_nodes, max_edges):
    # Equal capacities at the two highest grouped levels force a unary root.
    stream = [CHUNK]
    while stream[-1] < r.size:
        stream.append(stream[-1] * FANOUT)
    shapes = {'stream': stream, 'paged': [PAGE, *stream] if r.size else [PAGE],
              'grouped': [GROUP_LEAF, *stream, stream[-1]] if r.size else [GROUP_LEAF]}
    candidates = {k: v for k, v in shapes.items() if len(v) == r.height + 1}
    seen = {}
    edges = branches = 0

    def visit(key, size, height):
        nonlocal edges, branches
        _digest(key)
        if key in seen:
            _require(seen[key] == (size, height), 'inconsistent block shape')
            return
        _require(len(seen) < max_nodes, 'layout node limit')
        seen[key] = (size, height)
        if not height:
            _require(size <= CHUNK, 'oversized leaf reference')
            return
        children = pack._block(key, size, height)
        branches += 1
        edges += len(children)
        _require(edges <= max_edges, 'layout edge limit')
        for name, capacity in tuple(candidates.items()):
            width = capacity[height - 1]
            if (size > capacity[height] or children[-1][1] > width
                    or any(n != width for _, n in children[:-1])):
                del candidates[name]
        # Continue structural validation even if no stock shape remains.
        for child, n in children:
            visit(child, n, height - 1)

    visit(r.root, r.size, r.height)
    return tuple(candidates), len(seen), branches, edges


def checked_append(pack, expected_package, pin, data, *, layout, evidence=None,
                   max_nodes=8192, max_edges=65536):
    """Check the committed shape afresh, append in one owned batch, and return its new Pin.

    Requires a trusted local package and exclusive use of this handle. This is
    a geometry check, not verification of retained payloads or authorization.
    """
    return _checked_append(pack, expected_package, pin, data, layout, evidence, max_nodes, max_edges, False)


def checked_append_grouped_large(pack, expected_package, pin, data, *, max_nodes, max_edges, evidence=None):
    """Append grouped bytes after a fresh large-budget check. Both input limits are mandatory."""
    return _checked_append(pack, expected_package, pin, data, 'grouped', evidence, max_nodes, max_edges, True)


def _checked_append(pack, expected_package, pin, data, layout, evidence, max_nodes, max_edges, large):
    _require(pack.writable and not pack.db.in_transaction and getattr(pack, '_batch', None) is None,
             'idle writable package required')
    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    _require(type(pin) is Pin, 'invalid pin')
    _digest(pin.generation)
    _require(pack.head == pin.generation, 'stale generation')
    _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
    _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2, 'invalid append')
    if layout == 'grouped':
        db = pack.db
        version = db.execute('PRAGMA data_version').fetchone(), db.total_changes
    inspect = check_layout_large if large else check_layout
    checked = inspect(pack, expected_package, pin, max_nodes=max_nodes, max_edges=max_edges)
    _require(layout in checked.compatible, 'tree does not match append layout')
    _require(checked.logical_bytes + len(data) < 2**63, 'invalid append')

    # The workspace checks the generation under its write lock. Append resolves
    # the same binding and checks its revision again before storing any blocks.
    with pack.workspace(expected=pin.generation, evidence=evidence) as writer:
        _require(pack.id == expected_package, 'wrong package')
        if layout == 'grouped':
            # Reject even catalog writes that did not advance the generation.
            # The aligned volume also checks its serial at workspace entry.
            writer._active()
            _require(writer.pack is pack and pack.db is db and writer.base == pin.generation
                     and version == (db.execute('PRAGMA data_version').fetchone(), db.total_changes),
                     'catalog changed during layout check')
            _require(db.execute('SELECT id FROM package LIMIT 2').fetchall() == [(expected_package,)],
                     'wrong package')
            _require(pack.blocks is None and (pack.volume is None or pack.volume.provider is None),
                     'grouped append requires local blocks')
            r = pack.resolve(pin.resource, pin.representation)
            _require((r.resource_id, r.representation_id, r.revision, r.kind, r.root, r.size, r.height)
                     == (pin.resource, pin.representation, pin.revision, 'bytes', checked.root,
                         checked.logical_bytes, checked.height), 'changed append binding')
            revision = writer._append_tail(r, data, layout)
        else:
            revision = writer.append(pin.resource, data, rep=pin.representation,
                                     expected=pin.revision, layout=layout)
    return Pin(writer.generation, pin.resource, pin.representation, revision)
