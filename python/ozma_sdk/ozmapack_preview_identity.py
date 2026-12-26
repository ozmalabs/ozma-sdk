# SPDX-License-Identifier: MIT
"""Narrow, read-only check of an explicitly trusted compact preview manifest."""

from dataclasses import dataclass

from .ozmapack import _hash, _json, _object, _require
from .ozmapack_batch_comparison import Context, _context, _layouts
from .ozmapack_batch_relayout import BatchRelayout, estimate_batch_relayout
from .ozmapack_dependencies import Pin, dependencies_large
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class PreviewManifest:
    context: Context
    layouts: tuple
    tip: str
    pins: tuple  # source, post-conversion, then every generation, in binding order
    roots: tuple
    policy_ids: tuple  # independently trusted per-position digests


def _snapshot(pack, package_id, head):
    db = pack.db
    _require(not pack.writable and pack.volume is None and pack.blocks is None and not db.in_transaction,
             'idle read-only local compact package required')
    _require(pack.id == package_id and pack.head == head, 'stale or wrong catalog')
    return db, db.execute('PRAGMA data_version').fetchone(), db.total_changes


def _chain(pack, groups):
    # Only genesis and explicit, complete groups. Each change must correspond
    # to a changed binding in that group; the catalog orders changes by key.
    db = pack.db
    previous = None
    lineage = {}
    count = 0
    for seq, group in enumerate(((), *groups)):
        row = db.execute('SELECT hash,parent FROM generations WHERE seq=?', (seq,)).fetchone()
        _require(row is not None and row[1] == previous, 'broken generation chain')
        point = row[0]
        changed = {}
        for pin in group:
            _require(pin.generation == point, 'unexpected generation')
            binding = pin.resource, pin.representation
            prior, last = lineage.get(binding, (None, None))
            if pin.revision != prior:
                changed[binding] = (prior, pin.revision, last)
        keys = sorted(changed)
        _require(bool(keys) == bool(seq), 'empty or repeated generation')
        hashes = []
        for i, record in enumerate(db.execute('SELECT position,hash,resource,rep,prior,revision,previous,evidence '
                                              'FROM changes WHERE seq=? ORDER BY position LIMIT ?', (seq,len(keys)+1))):
            pos, key, name, rep, prior, revision, last, text = record
            _require(i < len(keys) and i == pos and (name,rep) == keys[i]
                     and changed[keys[i]] == (prior,revision,last), 'unexpected change')
            _object(text)
            _require(_hash(['change', *record[2:]]) == key, 'invalid change')
            hashes.append(key)
            lineage[name,rep] = (revision,key)
        _require(len(hashes) == len(keys) and _hash(['generation',pack.id,seq,previous,hashes]) == point,
                 'invalid generation')
        previous = point
        count += len(keys)
    for table, expected in (('generations', len(groups)+1), ('changes', count)):
        rows = db.execute(f'SELECT 1 FROM {table} LIMIT ?', (expected+1,))
        _require(sum(1 for _ in rows) == expected, 'unlisted catalog history')


def verify_preview(source, preview, trusted, *, context, batch, policy, max_positions,
                   max_bytes, max_blocks, max_operations, max_new_bytes,
                   max_inventory_blocks, max_edges, max_memberships):
    """Check one trusted, genesis-based, plain-byte history; return None or raise.

    policy is an ordered tuple of (Pin, policy digest) pairs from the caller.
    Matching IDs cannot establish ownership, authorization or policy adequacy.
    The caller must independently trust the manifest, local catalogs and input
    scope. No receipt, grant, workload validation or automatic action is issued.
    """
    _require(type(trusted) is PreviewManifest and type(batch) is BatchRelayout, 'invalid preview inputs')
    _context(context)
    _context(trusted.context)
    _require(trusted.context == context, 'context mismatch')
    n = len(context.pins)
    _layouts(trusted.layouts, n)
    _digest(trusted.tip)
    pins = trusted.pins
    _require(type(max_positions) is int and 1 <= max_positions <= 128 and type(pins) is tuple
             and 2*n <= len(pins) <= max_positions and len(pins) % n == 0, 'invalid preview extent')
    for items in (trusted.roots, trusted.policy_ids, policy):
        _require(type(items) is tuple and len(items) == len(pins), 'incomplete preview evidence')
    for i, pin in enumerate(pins):
        base = context.pins[i % n]
        _require(type(pin) is Pin and type(pin.resource) is str and type(pin.representation) is str
                 and (pin.resource,pin.representation) == (base.resource,base.representation), 'wrong role order')
        for value in (pin.generation, pin.revision, trusted.roots[i], trusted.policy_ids[i]):
            _digest(value)
        pair = policy[i]
        _require(type(pair) is tuple and len(pair) == 2 and type(pair[0]) is Pin and type(pair[1]) is str
                 and pair == (pin,trusted.policy_ids[i]), 'policy evidence mismatch')
    _require(pins[:n] == context.pins and pins[-1].generation == trusted.tip, 'wrong endpoints')
    for limit, cap in ((max_inventory_blocks,32768),(max_edges,262144),(max_memberships,262144)):
        _require(type(limit) is int and 0 <= limit <= cap, 'invalid inventory limit')
    initial = _snapshot(source,context.package_id,context.head), _snapshot(preview,context.package_id,trusted.tip)
    _require(type(batch.items) is tuple and len(batch.items) == n, 'wrong batch size')
    fresh = estimate_batch_relayout(source,context.package_id,tuple(zip(context.pins,trusted.layouts)),
                                    expected_head=context.head,max_bytes=max_bytes,max_blocks=max_blocks,
                                    max_operations=max_operations,max_new_bytes=max_new_bytes)
    _require(fresh == batch, 'batch estimate mismatch')
    groups = tuple(pins[i:i+n] for i in range(0,len(pins),n))
    _chain(source,groups[:1])
    unchanged = all(item.estimate.unchanged for item in fresh.items)
    if unchanged:
        _require(groups[1] == groups[0], 'expected unchanged conversion')
    _chain(preview,groups[:1]+groups[2:] if unchanged else groups)
    for i,item in enumerate(fresh.items):
        e = item.estimate
        pin = context.pins[i]
        r = source.resolve(pin.resource,pin.representation,at=context.head)
        revision = _hash(['revision',pin.resource,pin.representation,r.kind,_json(r.metadata),e.root,
                          e.logical_bytes,e.height])
        _require(r.root == trusted.roots[i] and e.root == trusted.roots[n+i]
                 and groups[1][i].revision == revision, 'conversion binding mismatch')
    inv = dependencies_large(preview,context.package_id,pins,max_blocks=max_inventory_blocks,
                             max_edges=max_edges,max_memberships=max_memberships)
    _require(inv.roots == trusted.roots, 'preview root mismatch')
    for pin in pins:
        _require(preview.resolve(pin.resource,pin.representation,at=pin.generation).kind == 'bytes',
                 'plain bytes required')
    _require(initial == (_snapshot(source,context.package_id,context.head),
                         _snapshot(preview,context.package_id,trusted.tip)), 'catalog changed during check')
