# SPDX-License-Identifier: MIT
"""Bounded local block dependencies for explicit OzmaPack snapshot bindings."""

from dataclasses import dataclass

from .ozmapack import _id, _json, _require


@dataclass(frozen=True)
class Pin:
    generation: str
    resource: str
    representation: str
    revision: str


@dataclass(frozen=True)
class Dependency:
    height: int  # zero is a leaf, including the empty leaf
    logical_bytes: int
    block_bytes: int  # raw payload, excluding catalog and alignment
    children: tuple  # ordered child hashes, including repeated slots
    references: tuple  # indexes into Inventory.pins


@dataclass(frozen=True)
class Inventory:
    package_id: str
    pins: tuple
    roots: tuple  # positionally paired with pins; roots can also be children
    blocks: dict  # digest -> Dependency


def dependencies(pack, pins, *, max_blocks=8192, max_edges=65536, max_memberships=65536):
    """Enumerate stored trees in one stable, already trusted local package.

    Pins must name committed bindings at explicit generation hashes. Identical
    requests retain distinct indexes. Limits count distinct blocks, child slots
    across distinct branches, and (request index, block) pairs respectively.
    Return only a complete inventory. Does not verify catalog history, follow
    links, decode frames, open nested packs or enumerate catalog/bootstrap data.
    """
    return _dependencies(pack, pins, max_blocks, max_edges, max_memberships, (8192, 65536, 65536))


def dependencies_large(pack, expected_package, pins, *, max_blocks, max_edges, max_memberships):
    """Complete local inventory with explicit larger budgets and a trusted package ID.

    Same pin, traversal and membership semantics as dependencies. Hard caps:
    32768 distinct blocks, 262144 child slots and 262144 pin-block pairs.
    Reads and validates leaf payloads as well as branches. No partial results.
    """
    return _large_inventory(pack, expected_package, pins, max_blocks, max_edges, max_memberships)


def _owner_limit(value):
    _require(type(value) is int and 1 <= value <= 1152, 'invalid owner limit')
    return value


def _large_inventory(pack, expected_package, pins, max_blocks, max_edges, max_memberships, read_block=None, *, owner_limit=128):
    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    return _dependencies(pack, pins, max_blocks, max_edges, max_memberships, (32768, 262144, 262144), read_block, owner_limit=owner_limit)


def _dependencies(pack, pins, max_blocks, max_edges, max_memberships, caps, read_block=None, *, owner_limit=128):
    _require(type(pins) in (list, tuple) and 1 <= len(pins) <= _owner_limit(owner_limit), 'invalid pin count')
    pins = tuple(pins)
    for limit, cap in zip((max_blocks, max_edges, max_memberships), caps):
        _require(type(limit) is int and 0 <= limit <= cap, 'invalid dependency limit')
    _require(not pack.db.in_transaction and pack.blocks is None
             and (pack.volume is None or pack.volume.provider is None), 'committed local package required')

    def digest(value):
        _require(type(value) is str and len(value) == 64
                 and all(c in '0123456789abcdef' for c in value), 'invalid digest')

    roots = []
    for pin in pins:
        _require(type(pin) is Pin, 'invalid pin')
        digest(pin.generation)
        digest(pin.revision)
        for name in (pin.resource, pin.representation):
            _require(type(name) is str and len(name) <= 4096, 'invalid binding')
            _id(name)
        r = pack.resolve(pin.resource, pin.representation, at=pin.generation)
        _require(r.revision == pin.revision, 'revision mismatch')
        digest(r.root)
        roots.append((r.root, r.size, r.height))

    nodes = {}
    owners = {}
    edges = memberships = 0

    def visit(key, size, height, index):
        nonlocal edges, memberships
        if key in nodes:
            _require(nodes[key][:2] == (size, height), 'inconsistent block shape')
            # Requests run in order. A repeated slot within this request is done.
            if owners[key][-1] == index:
                return
        _require(memberships < max_memberships, 'dependency membership limit')
        memberships += 1
        if key not in nodes:
            _require(len(nodes) < max_blocks, 'dependency block limit')
            block = (pack._block if read_block is None else read_block)(key, size, height)
            children = ()
            if height:
                edges += len(block)
                _require(edges <= max_edges, 'dependency edge limit')
                for child, _ in block:
                    digest(child)
                children = tuple(map(tuple, block))
                length = len(_json(['branch', block]).encode())
            else:
                length = len(block)
            nodes[key] = size, height, length, children
            owners[key] = []
        owners[key].append(index)
        for child, count in nodes[key][3]:
            visit(child, count, height - 1, index)

    for index, root in enumerate(roots):
        visit(*root, index)
    blocks = {key: Dependency(h, size, length, tuple(k for k, _ in children), tuple(owners[key]))
              for key, (size, h, length, children) in nodes.items()}
    return Inventory(pack.id, pins, tuple(root[0] for root in roots), blocks)
