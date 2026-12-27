# SPDX-License-Identifier: MIT
"""Read-only accounting for an explicit trace in a trusted retained catalog."""

from dataclasses import dataclass

from .ozmapack import _id, _require
from .ozmapack_dependencies import Pin, dependencies_large
from .ozmapack_layout import _digest


@dataclass(frozen=True)
class EditCost:
    head: str
    requested_bytes: int
    committed: bool
    changes: int
    new_revisions: int
    added_blocks: int
    added_leaf_bytes: int
    added_branch_bytes: int

    @property
    def added_bytes(self):
        return self.added_leaf_bytes + self.added_branch_bytes


@dataclass(frozen=True)
class EditCosts:
    package_id: str
    base_head: str
    head: str
    steps: tuple
    retained_blocks: int
    retained_bytes: int
    history_only_blocks: int
    history_only_bytes: int

    @property
    def requested_bytes(self):
        return sum(s.requested_bytes for s in self.steps)

    @property
    def added_bytes(self):
        return sum(s.added_bytes for s in self.steps)

    @property
    def added_blocks(self):
        return sum(s.added_blocks for s in self.steps)

    @property
    def added_generations(self):
        return sum(s.committed for s in self.steps)

    @property
    def added_changes(self):
        return sum(s.changes for s in self.steps)

    @property
    def added_revisions(self):
        return sum(s.new_revisions for s in self.steps)


def measure_edit_costs(pack, expected_package, trace, *, base_head, expected_head,
                       max_steps, max_requested_bytes, max_changes, max_blocks,
                       max_payload_bytes, max_edges, max_memberships):
    """Measure retained payload amplification, including pre-trace reuse.

    Each (resulting head, requested bytes) is one caller-attested workspace
    or a skipped request repeating the preceding head. Include all commits
    after base_head. Use a stable, verified local catalog with complete history.
    """
    _id(expected_package)
    _digest(base_head)
    _digest(expected_head)
    for n, cap in ((max_steps, 1024), (max_requested_bytes, 128*1024**2), (max_changes, 128),
                   (max_blocks, 32768), (max_payload_bytes, 128*1024**2),
                   (max_edges, 262144), (max_memberships, 262144)):
        _require(type(n) is int and 0 <= n <= cap, 'invalid edit limit')
    _require(type(trace) in (tuple, list) and len(trace) <= max_steps, 'edit step limit')
    trace = tuple(trace)
    commits = []
    previous = base_head
    requested = 0
    for pair in trace:
        _require(type(pair) is tuple and len(pair) == 2, 'invalid edit step')
        head, size = pair
        _digest(head)
        _require(type(size) is int and 0 <= size <= max_requested_bytes-requested, 'requested byte limit')
        requested += size
        if head != previous:
            commits.append(head)
        previous = head
    _require(previous == expected_head, 'trace end mismatch')
    db, volume = pack.db, pack.volume

    def snapshot():
        _require(pack.db is db and not db.in_transaction and pack.blocks is None and pack.volume is volume
                 and (volume is None or volume.provider is None), 'idle local package required')
        _require(pack.id == expected_package and pack.head == expected_head, 'wrong package or stale head')
        if volume:
            _require(volume.latest()[0] == volume.serial, 'stale volume; reopen')
        return db.execute('PRAGMA data_version').fetchone(), db.total_changes

    initial = snapshot()
    heads = [row[0] for row in db.execute('SELECT hash FROM generations ORDER BY seq LIMIT ?', (max_changes+2,))]
    _require(len(heads) <= max_changes+1, 'history change limit')
    _require(base_head in heads and heads[heads.index(base_head)+1:] == commits, 'incomplete edit trace')
    counts = {h: [0, 0, 0, 0, 0] for h in heads}
    live, pins, revisions = {}, [], set()
    query = 'SELECT seq,resource,rep,revision FROM changes ORDER BY seq,position LIMIT ?'
    for i, (seq, key, rep, revision) in enumerate(db.execute(query, (max_changes+1,))):
        _require(i < max_changes, 'history change limit')
        _require(0 < seq < len(heads), 'invalid change sequence')
        h = heads[seq]
        counts[h][0] += 1
        if revision is None:
            live.pop((key, rep), None)
        else:
            counts[h][1] += int(revision not in revisions)
            revisions.add(revision)
            live[key, rep] = len(pins)
            pins.append(Pin(h, key, rep, revision))
    # Bound stored payload before the inventory fetches any tree blocks.
    column = 'data' if volume else 'length(data)'
    payload = blocks = 0
    for (value,) in db.execute(f'SELECT {column} FROM blocks LIMIT ?', (max_blocks+1,)):
        _require(blocks < max_blocks, 'stored block limit')
        blocks += 1
        payload += volume.span(value)[1] if volume else value
        _require(payload <= max_payload_bytes, 'retained payload limit')
    nodes = {}
    if pins:
        nodes = dependencies_large(pack, expected_package, pins, max_blocks=max_blocks, max_edges=max_edges,
                                   max_memberships=max_memberships).blocks
    _require(len(nodes) == blocks and sum(b.block_bytes for b in nodes.values()) == payload,
             'unreferenced or inconsistent blocks')
    active = set(live.values())
    old_count = old_bytes = 0
    for block in nodes.values():
        row = counts[pins[block.references[0]].generation]
        row[2] += 1
        row[4 if block.height else 3] += block.block_bytes
        if active.isdisjoint(block.references):
            old_count += 1
            old_bytes += block.block_bytes
    steps = []
    previous = base_head
    for h, size in trace:
        steps.append(EditCost(h, size, h != previous, *(counts[h] if h != previous else (0,)*5)))
        previous = h
    _require(snapshot() == initial, 'catalog changed during measurement')
    return EditCosts(expected_package, base_head, expected_head, tuple(steps), blocks, payload, old_count, old_bytes)
