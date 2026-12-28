# Ozma SDK for Python

Install from a pinned SDK checkout (`python -m pip install ./python` from the
SDK root). No runtime dependencies are required.
The Python package has not yet been published to a package index.

## OzmaPack

Choose a layout per resource: `stream` uses 64 KiB leaves for sequential
access, `paged` uses 4 KiB pages for small edits and sparse writes, and
`grouped` uses 16 KiB leaves for plain bytes. Grouped append checks the
input tree and refuses more than 8,192 distinct nodes or 65,536 child slots.
For grouped sparse edits, call `grouped_sparse_write`, `grouped_truncate`
or `grouped_punch`. For stream resources use `stream_sparse_write`,
`stream_truncate` or `stream_punch`. For paged resources use
`paged_sparse_write`, `paged_truncate` or `paged_punch`.
Supply the expected revision and
explicit `max_nodes` and `max_edges` limits for the source tree. These
edits preserve the layout of nonempty resources.
All three can share a package and a revision history. This example creates a disposable
package and checks the layout of a committed resource before appending:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import checked_append

with TemporaryDirectory() as directory:
    with Package.create(Path(directory) / 'example.ozma', package_id='example') as pack:
        with pack.workspace(expected=pack.head) as writer:
            writer.put('index', b'first page', layout='paged')
            revision = writer.put('log', b'one\n', layout='stream')
        pin = Pin(pack.head, 'log', 'native', revision)
        updated = checked_append(pack, 'example', pin, b'two\n', layout='stream')
        assert pack.resolve('log', at=updated.generation).read(0, 8) == b'one\ntwo\n'
        assert pack.resolve('log', at=pin.generation).read(0, 8) == b'one\n'
```

The layout check inspects tree structure. Verify content separately against
an independently retained head. See [editing and conversion](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/ozmapack.md),
[thin packages and cache partitions](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/ozmapack-storage.md)
and [replica and fragment verification](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/ozmapack-protection.md).

### Budget two edits sharing a source tree

These two bindings share a root. Each inspection visits one branch with
two references to the same leaf. Count the branch and leaf once per walk,
and charge both child slots. Reserve a second walk for each writer check.
Keep the local package stable and exclusively controlled throughout.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout_strict

def inspect_pair(pack, pins, nodes, edges):
    checks = []
    for pin in pins:
        shape = check_layout_strict(pack, 'pair', pin,
            max_nodes=nodes // 2, max_edges=edges // 2)
        nodes -= 2 * shape.nodes
        edges -= 2 * shape.edges
        checks.append(shape)
    return checks

with TemporaryDirectory() as tmp:
    with Package.create(Path(tmp) / 'pair', package_id='pair') as pack:
        with pack.workspace(expected=pack.head) as w:
            first = w.put('a', b'x' * 8192, layout='paged')
            second = w.put('b', b'x' * 8192, layout='paged')
        head = pack.head
        pins = (Pin(head, 'a', 'native', first), Pin(head, 'b', 'native', second))
        try:
            inspect_pair(pack, pins, 8, 7)
        except ValueError as failure:
            assert 'layout edge limit' in str(failure)
        else:
            raise AssertionError('short allowance accepted')
        assert pack.head == head

        # Start a separate attempt with a fresh allowance.
        shapes = inspect_pair(pack, pins, 8, 8)
        assert shapes[0].root == shapes[1].root
        # Each punch rereads the two-slot root once during rebuilding.
        with pack.workspace(expected=head) as w:
            for pin, shape in zip(pins, shapes, strict=True):
                w.paged_punch(pin.resource, 0, 1, expected=pin.revision,
                              max_nodes=shape.nodes, max_edges=shape.edges,
                              max_rebuild_edges=2)
        for pin in pins:
            assert pack.resolve(pin.resource).read(0, 2) == b'\0x'
            assert pack.resolve(pin.resource, at=head).read(0, 2) == b'xx'
```

Strict preflight checks the remaining slot allowance before decoding each
branch. The successful attempt allows eight slots for inspection and four
more for rebuilding. Repeated branch reads count each time during rebuilding.
Raw reads, byte scanning and newly stored blocks require separate budgets.
Let a failed edit escape the workspace to roll back the batch.

### Admit a mixed sparse batch before opening a workspace

Punch one byte in three representations and append to a fourth. Budget
decoded child slots and existing leaf bytes separately. Charge each binding
for its estimate and writer traversal, even when bindings share blocks.
Keep exclusive control of the local package from pin selection through commit.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_append_estimate import estimate_append
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_sparse_estimate import estimate_sparse_rebuild

def edit_batch(pack, head, pins, log, *, slots, leaf_bytes):
    plans = []
    for pin in pins:
        plan = estimate_sparse_rebuild(pack, 'mixed', pin,
            layout=pin.representation, operation='punch', offset=0, length=1,
            max_nodes=32, max_edges=min(32, slots))
        slots -= plan.source.edges + plan.revalidation_edges + plan.rebuild_edges
        leaf_bytes -= plan.writer_leaf_bytes
        if slots < 0 or leaf_bytes < 0:
            return None
        plans.append(plan)
    tail = estimate_append(pack, 'mixed', log, layout='paged', length=1, max_edges=min(32, slots))
    if tail.preflight_slots + tail.writer_edges > slots or tail.writer_leaf_bytes > leaf_bytes:
        return None

    with pack.workspace(expected=head) as w:
        for plan in plans:
            pin = plan.source.pin
            punch = getattr(w, plan.layout + '_punch')
            punch(pin.resource, 0, 1, rep=pin.representation, expected=pin.revision,
                  max_nodes=plan.revalidation_nodes, max_edges=plan.revalidation_edges,
                  max_rebuild_edges=plan.rebuild_edges, max_leaf_bytes=plan.writer_leaf_bytes)
        w.bounded_append(log.resource, b'!', rep=log.representation, layout=tail.layout,
                         expected=log.revision, max_edges=tail.writer_edges,
                         max_leaf_bytes=tail.writer_leaf_bytes)
    return plans, tail

with TemporaryDirectory() as tmp:
    with Package.create(Path(tmp) / 'mixed', package_id='mixed') as pack:
        with pack.workspace(expected=pack.head) as w:
            revisions = {k: w.put('data', b'x' * 65537, rep=k, layout=k)
                         for k in ('stream', 'grouped', 'paged')}
            log_rev = w.put('data', b'x' * 4099, rep='log', layout='paged')
        head = pack.head
        pins = [Pin(head, 'data', k, rev) for k, rev in revisions.items()]
        log = Pin(head, 'data', 'log', log_rev)
        short_slots = edit_batch(pack, head, pins, log, slots=88, leaf_bytes=86019)
        short_bytes = edit_batch(pack, head, pins, log, slots=89, leaf_bytes=86018)
        assert short_slots is None and short_bytes is None and pack.head == head
        plans, tail = edit_batch(pack, head, pins, log, slots=89, leaf_bytes=86019)
        assert pack.head != head
        assert pack.resolve('data', 'log').read(4096, 4) == b'xxx!'
        assert pack.resolve('data', 'log', at=head).read(4096, 4) == b'xxx'
        for k in revisions:
            assert pack.resolve('data', k).read(0, 2) == b'\0x'
            assert pack.resolve('data', k, at=head).read(0, 2) == b'xx'
```

The punches cost 29 slots to estimate, 29 to revalidate and 27 to rebuild.
They read one old leaf each (65,536 + 16,384 + 4,096 bytes). The append
adds two slots to estimate, two to write and three old tail bytes. The exact
attempt therefore needs 89 slots and 86,019 source bytes. Output deduplication
comparisons and general I/O are outside these limits.
A strict source check can also raise `ValueError` if its own limit runs out.
Each retry spends a fresh allowance, including inspection work. Estimates
grant no authority: check the expected head and each revision as above. If
the source changes, review fresh pins and estimate again. Let writer errors
escape the workspace to roll back the batch.

### Limit output comparisons separately

Both one-byte appends read the same two-byte tail and decode no branches.
The first creates `abd` (one new block, three raw bytes, no comparisons).
The second compares all three bytes of the existing `abc` block and stores
no new blocks. Source estimates alone cannot predict hits.
Keep exclusive control of the local package throughout.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_append_estimate import estimate_append
from ozma_sdk.ozmapack_dependencies import Pin

def append_pair(pack, head, revisions, *, blocks=1, raw=3, calls=1, budget=3):
    plans = [estimate_append(pack, 'demo', Pin(head, key, 'native', rev),
                             layout='stream', length=1, max_edges=0)
             for key, rev in revisions.items()]
    with pack.workspace(expected=head) as w:
        for plan, data, new, hits in [(plans[0], b'd', (blocks, raw), (0, 0)),
                                      (plans[1], b'c', (0, 0), (calls, budget))]:
            w.bounded_append(plan.pin.resource, data, expected=plan.pin.revision, layout='stream',
                             max_edges=plan.writer_edges, max_leaf_bytes=plan.writer_leaf_bytes,
                             max_new_blocks=new[0], max_new_bytes=new[1],
                             max_comparisons=hits[0], max_comparison_bytes=hits[1])
    return plans

with TemporaryDirectory() as directory:
    with Package.create(Path(directory)/'example', package_id='demo') as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put('existing', b'abc')
            revisions = {key: w.put(key, b'ab') for key in ('new', 'reuse')}
        head = pack.head
        refusals = []
        for short, reason in [(dict(blocks=0), 'new block count limit'),
                              (dict(raw=2), 'new block byte limit'),
                              (dict(calls=0), 'comparison count limit'),
                              (dict(budget=2), 'comparison byte limit')]:
            try:
                append_pair(pack, head, revisions, **short)
            except ValueError as error:
                if str(error) != reason:
                    raise
                refusals.append(str(error))
            assert pack.head == head
            assert all(pack.resolve(k).revision == rev for k, rev in revisions.items())
        plans = append_pair(pack, head, revisions)
        assert pack.head != head
        pack.verify(expected=pack.head)
        assert pack.resolve('new').read(0, 3) == b'abd'
        assert pack.resolve('reuse').read(0, 3) == b'abc'
```

Each edit has its own limits. New bytes count raw block payloads, including
serialized branches. File growth also depends on alignment and catalog costs.
Repeated hits count again, even within one workspace. An empty hit costs
one comparison and zero bytes. Let errors
escape the workspace to roll back earlier edits. Retry with fresh estimates
and allowances after confirming the head and revisions are unchanged.

### Compare complete output traces

`publish_traced_edit` **publishes a real generation**. Use separate, trusted
disposable packages under exclusive control. Here each layout changes the
first byte and then restores it. Both reference runs finish before we try
tighter output limits in a read-only comparison.

```python
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_output_comparison import (
    Edit, Emission, Limits, Receipt, Request, compare_output_histories)
from ozma_sdk.ozmapack_output_trace import TraceRequest, publish_traced_edit

def digest(data):
    return sha256(data).hexdigest()

base = b'a'*4096 + b'b'*4096
states = (base, b'X' + base[1:], base)
layouts = ('stream', 'paged')
scope = digest(b'local-v1:demo-grant:compact:native:x:sparse_write:0:' + base)
ids = tuple(digest(bytes([i]) + states[i-1] + states[i]) for i in (1, 2))
policies = (Limits(2, 8192, 1, 8192), Limits(2, 8192, 2, 5120))

def record(path, layout):
    with Package.create(path, package_id=layout) as pack:
        with pack.workspace(expected=pack.head) as w:
            rev = w.put('x', base, layout=layout)
        pin = Pin(pack.head, 'x', 'native', rev)
        traces = []
        for data in states[1:]:
            q = TraceRequest(layout, pin, layout, 'sparse_write', (0, data[:1]),
                             Limits(2, 8192, 2, 8192), max_edges=2, max_leaf_bytes=8192,
                             max_nodes=3, max_rebuild_edges=2)
            trace = publish_traced_edit(pack, q, max_emissions=2)
            traces.append(trace)
            pin = trace.after
    return tuple(traces)

def evidence(path, layout, traces, *, observed):
    edits = []
    with Package.open(path) as pack:
        info = pack.verify(expected=traces[-1].after.generation)
        if pack.id != layout or len(traces) != 2 or info['changes'] != 3 or info['generations'] != 4:
            raise ValueError('unexpected recording')
        for i, trace in enumerate(traces, 1):
            if (trace.package, trace.layout, trace.operation) != (layout, layout, 'sparse_write'):
                raise ValueError('different writer request')
            for pin, content in ((trace.before, states[i-1]), (trace.after, states[i])):
                r = pack.resolve('x', at=pin.generation)
                if pin != Pin(pin.generation, 'x', 'native', r.revision) or r.read(0, r.size) != content:
                    raise ValueError('different logical edit')
            # Only the first leaf changes. Paged also emits its two-child root.
            # The undo reuses both original records, in the same order.
            leaf = states[i][:4096] if layout == 'paged' else states[i]
            expected = (Emission(digest(b'\0' + leaf), i == 1, len(leaf)),)
            if layout == 'paged':
                root = pack.resolve('x', at=trace.after.generation).root
                expected += (Emission(root, i == 1, len(pack.block(root))),)
            edits.append(Edit(ids[i-1], trace.before.generation, trace.after.generation,
                              trace.outputs if observed else expected))
    origin = digest(path.read_bytes() + repr(traces).encode())  # Fixture-local only.
    return Receipt(scope, layout, origin, tuple(edits))

with TemporaryDirectory() as directory:
    paths = tuple(Path(directory)/k for k in layouts)
    runs = tuple((path, k, record(path, k)) for path, k in zip(paths, layouts))
    receipts = tuple(evidence(*run, observed=True) for run in runs)
    def compare(limits):
        def confirm(stage, request, rows):
            return (stage in ('start', 'release') and limits in policies and
                    request == Request(scope, ids, layouts, limits) and
                    rows == tuple(evidence(*run, observed=False) for run in runs))
        return compare_output_histories(Request(scope, ids, layouts, limits), receipts, confirm=confirm)

    by_count, by_bytes = map(compare, policies)
    assert [r.completed for r in by_count.rows] == [2, 0]
    assert [r.completed for r in by_bytes.rows] == [0, 2]
    assert by_count.authority == by_bytes.authority == 'none'
```

One new record per edit fits stream's 8 KiB leaf. Paged needs two records,
but its 4 KiB leaf and serialized branch fit the second policy's 5 KiB
allowance. The restore spends comparison allowances. Neither report grants
authority or predicts file growth. Keep logical edit IDs separate from each
physical recording's provenance. In production, independently check the
complete ordered evidence, source eligibility, writer semantics and current
permissions at both stages. A trace fingerprint alone cannot do that.

### Cap the length of an aligned package

`max_file_bytes` sets an inclusive ceiling on the entire aligned file's
length (`st_size`), including alignment gaps and the published catalog.
It applies across the workspace. Physical allocation and temporary files
are separate costs. Keep exclusive control of the file throughout.

```python
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from ozma_sdk import Package

def replace_value(path, head, limit):
    with Package.open(path, writable=True) as pack:
        with pack.workspace(expected=head, max_file_bytes=limit) as w:
            w.put('x', b'new')
        return pack.head

with TemporaryDirectory() as directory:
    path, trial = Path(directory)/'data', Path(directory)/'trial'
    with Package.create(path, alignment=4096) as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put('x', b'old')
        head = pack.head
    before = path.stat().st_size
    copyfile(path, trial)  # Measure this edit on a closed, disposable copy.
    expected = replace_value(trial, head, None)
    measured = trial.stat().st_size

    try:
        replace_value(path, head, measured - 1)
    except ValueError as error:
        if str(error) != 'file byte limit':
            raise
    else:
        raise AssertionError('expected catalog refusal')

    after_refusal = path.stat().st_size
    assert before < after_refusal < measured
    with Package.open(path) as pack:
        reopened = pack.head
        assert reopened == head and pack.resolve('x').read(0, 3) == b'old'
        pack.verify(expected=head)

    retried = replace_value(path, head, measured)
    final_size = path.stat().st_size
    assert final_size == measured and retried == expected != head
    with Package.open(path) as pack:
        pack.verify(expected=expected)
        assert pack.resolve('x').read(0, 3) == b'new'
```

Here the block fits but publishing the catalog would exceed the limit.
Let the error escape and reopen: a catalog refusal invalidates the writable
handle. The earlier write leaves an unpublished suffix. A new workspace
checks the existing file length **before** trimming that suffix, so a cap
below the current length also fails. Measure again if the file or edit changes.

### Snapshot first, then convert the copy

Keep exclusive control of both files. The snapshot and the conversion each
have their own absolute `max_file_bytes` ceiling. A file-limit refusal leaves
the published snapshot available for a fresh attempt. For other errors,
reopen and verify the head before deciding whether to retry.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin

def convert_snapshot(path, pin, limit, approvals):
    requests = ((pin, 'paged'),)
    def authorize(package, head, selection):
        approvals.append(limit)
        return (package, head, selection) == ('demo', pin.generation, requests)

    with Package.open(path, writable=True) as pack:
        return checked_batch_relayout(pack, 'demo', requests, expected_head=pin.generation,
            authorize=authorize, max_file_bytes=limit, max_bytes=8192,
            max_blocks=16, max_operations=128, max_new_bytes=8192)

with TemporaryDirectory() as directory:
    source, copy = Path(directory)/'original', Path(directory)/'copy'
    data = b'x' * 5000
    with Package.create(source, package_id='demo', alignment=4096) as pack:
        with pack.workspace(expected=pack.head) as w:
            rev = w.put('x', data, layout='stream')
        pin = Pin(pack.head, 'x', 'native', rev)
    original = source.read_bytes()  # Small disposable fixture.
    snapshot_cap, retry_cap = 384 * 1024, 1024 * 1024
    with Package.open(source) as pack:
        pack.snapshot(copy, alignment=65536, max_file_bytes=snapshot_cap)
    snapshot_size = copy.stat().st_size
    approvals = []
    try:
        convert_snapshot(copy, pin, snapshot_size, approvals)  # No room to grow.
    except ValueError as error:
        if str(error) != 'file byte limit':
            raise
    else:
        raise AssertionError('expected conversion refusal')
    with Package.open(copy) as pack:
        pack.verify(expected=pin.generation)
        assert pack.resolve('x').revision == pin.revision

    result = convert_snapshot(copy, pin, retry_cap, approvals)
    assert approvals == [snapshot_size, snapshot_size, retry_cap, retry_cap]
    assert result.committed and result.head != pin.generation
    with Package.open(copy) as pack:
        pack.verify(expected=result.head)
        assert pack.resolve('x').revision == result.pins[0].revision
        assert pack.resolve('x').read(0, len(data)) == data
        assert pack.resolve('x', at=pin.generation).revision == pin.revision
    assert source.read_bytes() == original
    final_size = copy.stat().st_size
    simultaneous = source.stat().st_size + final_size
    assert snapshot_size <= snapshot_cap and snapshot_size < final_size <= retry_cap
```

The helper checks approval before estimation and again before editing. This
fixture approves one exact selection. In an application, consult current
policy on every call, including retries.

`final_size` counts the converted copy alone. `simultaneous` includes the
retained original. In a mixed-layout trial, converting a separate working
copy before snapshotting produced a smaller final file but required more
space for files held together. Measure both orders for your data and
alignment. Logical file lengths exclude scratch files and do not measure
physical allocation.

### Estimate a conversion before writing

For a committed local package, estimate the target tree first. `new_bytes`
counts new raw block payloads at this catalog head. Disk usage also depends
on alignment, catalog growth and filesystem allocation. If the
layout changes, explicitly convert using both the estimated head and the
original revision. Pin the new generation before projecting its requirements.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin, dependencies_large
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout
from ozma_sdk.ozmapack_requirements import Request, Requirement, project_large
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims_large

with TemporaryDirectory() as directory:
    with Package.create(Path(directory) / 'demo.ozma', package_id='demo') as pack:
        with pack.workspace(expected=pack.head) as writer:
            rev = writer.put('notes', b'a' * 4096 + b'b', layout='stream')
        pin = Pin(pack.head, 'notes', 'native', rev)
        target = dict(layout='paged', max_bytes=8192)
        estimate = estimate_relayout(pack, 'demo', pin, **target, max_blocks=16, max_operations=64)
        if not estimate.unchanged:
            with pack.workspace(expected=estimate.catalog_head) as writer:
                rev = writer.relayout('notes', expected=pin.revision, **target)
            pin = Pin(pack.head, 'notes', 'native', rev)

        limits = dict(max_blocks=16, max_edges=16, max_memberships=16)
        tree = dependencies_large(pack, 'demo', [pin], **limits)
        assert tree.roots == (estimate.root,)
        rule = Requirement('editor', (('disk-a',),), (('ram', 'allow'),))
        request = Request(pin, rule)
        report = project_large(pack, 'demo', [request], scopes=('ram',), **limits,
            max_scope_rows=16, max_cache_indexes=16, max_survival_occurrences=16,
            max_survival_labels=16)
        cache = project_cache_claims_large(pack, 'demo', [Declaration(request, 'hot')],
            scopes=('ram',), scope='ram', partitions=('hot',), max_claims=16, **limits)
        assert report['authority'] == cache.authority == 'none'
        assert len(cache.claims) == 2
```

These small budgets fit this example. The large helpers require explicit
limits and reject over-budget selections. They describe the supplied requests;
they do not establish durability, authorize reads or populate a cache.
Include historical owners when their requirements still apply to shared blocks.

### Compare measured savings and account for retained history

For a compact local package, bind each measurement to the same trace, head,
source pin and each candidate's own root. These counts are synthetic; supply your own measured
scan calls and incremental edit bytes. The savings floor uses the objective's
units and includes equality. Advice never writes the package.

```python
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_layout_comparison import compare_layouts
from ozma_sdk.ozmapack_layout_advice import TraceMeasurement, advise_layout
from ozma_sdk.ozmapack_history_accounting import account_history
from ozma_sdk.ozmapack_reader import LeafPlan

with TemporaryDirectory() as tmp, Package.create(Path(tmp) / 'demo', package_id='demo') as pack:
    with pack.workspace(expected=pack.head) as w:
        rev = w.put('notes', b'a' * 65536 + b'end', layout='stream')
    old = Pin(pack.head, 'notes', 'native', rev)
    opts = dict(expected_head=old.generation, layouts=('stream', 'paged'),
                max_bytes=200000, max_blocks=128, max_operations=512)
    comparison = compare_layouts(pack, 'demo', old, **opts)
    trace = sha256(b'example: one scan and one edit, protocol v1').hexdigest()
    samples = [TraceMeasurement('demo', old.generation, old, option.estimate.layout,
                                option.estimate.root, trace, None, scans, edits)
               for option, (scans, edits) in zip(comparison.options, [(2, 60000), (17, 5000)])]
    advice = advise_layout(pack, 'demo', old, **opts, trace=trace, measurements=samples,
        objective='edit_bytes', minimum_savings=55000, max_scan_calls=20,
        max_conversion_bytes=100000, max_new_bytes=100000, max_gap_bytes=None)
    assert advice.outcome == 'alternative' and advice.selected == 'paged'

    # Explicit example choice after review; advice itself grants no permission.
    with pack.workspace(expected=old.generation) as w:
        rev = w.relayout('notes', expected=old.revision, layout='paged', max_bytes=100000)
    new = Pin(pack.head, 'notes', 'native', rev)
    tree = dependencies(pack, [old, new])
    plans = [(key, LeafPlan(block.logical_bytes, (f'copy-{i}',)))
             for i, (key, block) in enumerate(tree.blocks.items()) if block.height == 0]
    history = account_history(pack, 'demo', baseline_pins=[old], current_pins=[new],
        entries=plans, scope='demo', max_blocks=128, max_edges=128, max_memberships=128,
        max_entries=128, max_locations=128, max_piece_bytes=200000)
    assert history.shared.piece_bytes == 3  # one copy of the shared tail
    assert history.authority == advice.authority == 'none'

    # Keep the original copies and add a second copy of the shared tail.
    from ozma_sdk.ozmapack_history_plan_delta import history_plan_delta

    prior = [(k, p) for k, p in plans if 0 in tree.blocks[k].references]
    proposed = [(k, LeafPlan(p.length, p.copies + ('tail-backup',))
                 if len(tree.blocks[k].references) == 2 else p) for k, p in plans]
    delta = history_plan_delta(pack, 'demo', baseline_pins=[old], current_pins=[new],
        baseline_entries=prior, union_entries=proposed, scope='demo', max_blocks=128,
        max_edges=128, max_memberships=128, max_entries=128, max_locations=128,
        max_piece_bytes=200000, max_staged_bytes=4099)
    assert delta.shared.staged_bytes == 3
    assert delta.total.staged_bytes == 4099  # one distinct page plus the backup
```

Ties and missing evidence select no layout. Supply every retained role and
one complete plan per digest. Extra protection on a shared leaf belongs to
`shared`, so `added_only` alone cannot measure the change in planned bytes.
Use the actual baseline plans in production. The staging budget counts fresh
pieces before subtracting removals. A proposed removal does not authorize deletion.

### Compare two batches, then approve an exact request separately

Measure on disposable copies. Here `index` and `log` have symmetric data,
so swapping their layouts ties. Count uncached traffic separately, then
prime a fresh cache and replay the trace. Measure peak over both passes.

```python
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement, compare_batches
from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout

def tag(text):
    return sha256(text.encode()).hexdigest()

def measure(pack, ctx, layouts):
    with TemporaryDirectory() as tmp:
        local, thin = Path(tmp) / 'trial', Path(tmp) / 'thin'
        pack.snapshot(local)
        store, traffic = {}, []
        with Package.open(local, writable=True) as trial:
            with trial.workspace(expected=ctx.head) as w:
                for pin, layout in zip(ctx.pins, layouts, strict=True):
                    w.relayout(pin.resource, rep=pin.representation, expected=pin.revision,
                               layout=layout, max_bytes=40000)
            current = tuple(Pin(trial.head, p.resource, 'native', trial.resolve(p.resource).revision)
                            for p in ctx.pins)
            tree = dependencies(trial, ctx.pins + current)
            retained = sum(b.block_bytes for b in tree.blocks.values())
            trial.thin(thin, publish=store.__setitem__)

        def fetch(key):
            traffic.append(len(store[key]))
            return store[key]

        with Package.open(thin, blocks=fetch) as reader:
            def scan():
                traffic.clear()
                for p in ctx.pins:
                    data = reader.resolve(p.resource).read(0, 32769)
                    assert data == pack.resolve(p.resource, at=p.generation).read(0, 32769)
                return len(traffic), sum(traffic)

            cold = scan()
            reader.enable_block_cache(max_bytes=ctx.capacity, authorize=store.__contains__,
                                      admit=lambda key, size: True)
            scan()  # prime
            warm = scan()
            costs = Costs(retained, *cold, *warm, reader.block_cache_peak_bytes())
        return Measurement(ctx, layouts, tree.roots[len(ctx.pins):], costs)

with TemporaryDirectory() as tmp, Package.create(Path(tmp) / 'source', package_id='demo') as pack:
    with pack.workspace(expected=pack.head) as w:
        a = w.put('index', b'a' * 32769, layout='stream')
        b = w.put('log', b'b' * 32769, layout='stream')
    head = pack.head
    pins = (Pin(head, 'index', 'native', a), Pin(head, 'log', 'native', b))
    ctx = Context('demo', head, pins, tag('index then log: full cold, prime, warm'),
                  tag('all present leaves'), tag('one copy per digest'), tag('admit all'), 4096)
    choices = [('grouped', 'paged'), ('paged', 'grouped')]
    limits = dict(max_bytes=200000, max_blocks=128, max_operations=1024, max_new_bytes=200000)
    def compare(samples):
        return compare_batches(pack, ctx, alternatives=choices, measurements=samples,
                               ceilings={}, **limits)

    rows = [measure(pack, ctx, choices[0])]
    partial = compare(rows)
    assert partial.outcome == 'incomplete' and not partial.rows
    rows.append(measure(pack, ctx, choices[1]))
    report = compare(rows)
    if report.outcome != 'complete':
        raise RuntimeError(report.reason or report.outcome)
    assert report.authority == 'none'
    assert len(report.frontier) == 2 and rows[0].costs == rows[1].costs
    assert rows[0].costs.peak == 4096
    assert pack.head == head

    # A separate review explicitly requests paged index and grouped log.
    request = ((pins[0], 'paged'), (pins[1], 'grouped'))
    def commit(approve):
        return checked_batch_relayout(pack, 'demo', request, expected_head=head,
                                      authorize=approve, **limits)

    try:
        commit(lambda *args: False)
    except PermissionError:
        assert pack.head == head
    else:
        raise AssertionError('denied request committed')

    # Stand-in for an independent grant on this disposable package only.
    grant = ('demo', head, ((pins[0], 'paged'), (pins[1], 'grouped')))
    result = commit(lambda package, point, ordered: (package, point, ordered) == grant)
    assert result.committed and result.head != head
    for old, new in zip(pins, result.pins, strict=True):
        prior = pack.resolve(old.resource, at=old.generation)
        now = pack.resolve(new.resource, at=new.generation)
        assert prior.revision == old.revision and now.revision == new.revision
        assert prior.read(0, 32769) == now.read(0, 32769)
```

Stop on incomplete or infeasible results. A complete frontier can contain
ties or trade-offs; its order grants no preference or permission. In production,
use a live, side-effect-free approval callback for the exact package, head and
ordered requests. The helper checks before preflight and again before writing.
After interruption, reopen and check the visible generation before acting.


### Check a retained preview against two protection ceilings

Keep the baseline, conversion and edit pins, even when two positions share
a leaf. Here a three-byte copy stays in the plan, another drops out and two
new copies enter. Staging needs six bytes before removals; the final plan
needs nine. Neither ceiling measures physical allocation.

```python
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_preview_identity import PreviewManifest, verify_preview
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_verified_comparison import (
    Preview, TrustedOption, TrustedSelection, compare_verified,
)

def tag(label):
    return sha256(label.encode()).hexdigest()

def point(p):
    return Pin(p.head, 'note', 'native', p.resolve('note').revision)

with TemporaryDirectory() as tmp:
    base, trial = Path(tmp) / 'base', Path(tmp) / 'trial'
    with Package.create(base, package_id='demo') as p:
        with p.workspace(expected=p.head) as w:
            w.put('note', b'abc')
        old = point(p)
        p.snapshot(trial)
    with Package.open(trial, writable=True) as p:
        with p.workspace(expected=old.generation) as w:
            w.relayout('note', layout='paged', expected=old.revision, max_bytes=3)
        converted = point(p)
        with p.workspace(expected=converted.generation) as w:
            w.patch('note', 0, b'X', expected=converted.revision)
        edited = point(p)

    with Package.open(base) as source, Package.open(trial) as preview:
        ctx = Context('demo', old.generation, (old,), tag('edit then read note'),
                      tag('local'), tag('retain history'), tag('uncached'), 0)
        pins = (old, converted, edited)
        tree = dependencies(preview, pins)
        ids = (tag('archive'), tag('working'), tag('current'))
        manifest = PreviewManifest(ctx, ('paged',), edited.generation, pins, tree.roots, ids)
        policy = ((old, tag('archive')), (converted, tag('working')), (edited, tag('current')))
        work = dict(max_bytes=64, max_blocks=64, max_operations=256, max_new_bytes=4096)
        bounds = dict(max_positions=16, max_inventory_blocks=64, max_edges=64, max_memberships=64)
        batch = estimate_batch_relayout(source, 'demo', ((old, 'paged'),),
                                        expected_head=ctx.head, **work)
        verify_preview(source, preview, manifest, context=ctx, batch=batch,
                       policy=policy, **work, **bounds)

        # Synthetic traffic: one three-byte provider read per pass, no cache.
        costs = Costs(sum(b.block_bytes for b in tree.blocks.values()), 1, 3, 1, 3, 0)
        sample = Measurement(ctx, ('paged',), (tree.roots[1],), costs)
        first = source.resolve('note').root  # stream leaf shared with the conversion
        last, = (k for k, b in tree.blocks.items() if not b.height and k != first)
        baseline = ((first, LeafPlan(3, ('keep', 'drop'))),)
        plans = ((first, LeafPlan(3, ('keep',))), (last, LeafPlan(3, ('a', 'b'))))
        selection = TrustedSelection('demo', baseline, (TrustedOption(manifest, sample, plans),))
        def compare(staging, final):
            return compare_verified(source, ctx, selection=selection, baseline=baseline,
                previews=(Preview(preview, sample, policy),), scope='demo', ceilings={},
                max_staging=staging, max_final=final, max_entries=16, max_locations=16,
                max_piece_bytes=128, **work, **bounds)

        assert compare(5, 9).rows[0].excluded_by == ('staging',)
        assert compare(6, 8).rows[0].excluded_by == ('final',)
        result = compare(6, 9)
        assert result.outcome == 'complete' and result.authority == 'none'
        assert preview.resolve('note', at=converted.generation).read(0, 3) == b'abc'
        assert preview.resolve('note').read(0, 3) == b'Xbc'
```

The example supplies both sides of the check. In production, establish the
trusted selection separately from observed policy, measurements and baseline.
Stop on mismatches or incomplete evidence. A complete comparison grants no
permission to write or delete pieces and does not prove their availability.


### Estimate, export and check a fresh aligned snapshot

Use stable files under exclusive control. This synthetic example assumes
read access and models a separate export grant. In production, obtain the
trusted head and live permissions independently. An estimate neither grants
access nor predicts catalog length, disk allocation or scratch space.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_snapshot_estimate import estimate_aligned_snapshot
from ozma_sdk.ozmapack_snapshot_readback import check_snapshot_readback

with TemporaryDirectory() as tmp:
    src, dst = Path(tmp) / 'source', Path(tmp) / 'fresh'
    with Package.create(src, package_id='demo', alignment=4096) as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put('note', b'old')
        prior = pack.head
        with pack.workspace(expected=prior) as w:
            w.put('note', b'new')
        head = pack.head

    limits = dict(expected_head=head, alignment=65536, max_blocks=16, max_bytes=4096)
    grant = ('demo', head, src, dst, 65536)  # fixture only
    with Package.open(src) as source:
        source.verify(expected=head)
        prefix = estimate_aligned_snapshot(source, 'demo', **limits, max_catalog_start=2**20)
        if (source.id, source.head, src, dst, limits['alignment']) != grant:
            raise PermissionError('export denied')
        source.snapshot(dst, alignment=limits['alignment'])

    with Package.open(src) as source, Package.open(dst) as copy:
        source.verify(expected=head)
        checked = check_snapshot_readback(source, copy, 'demo', **limits, max_length=2**20)
        copy.verify(expected=head)
        assert checked.estimate == prefix
        assert checked.committed_end == checked.file_length == dst.stat().st_size
        assert prefix.catalog_start + checked.catalog_bytes == checked.file_length
        offsets = {b.digest: b.start for b in checked.estimate.placements}
        for point, data in ((prior, b'old'), (head, b'new')):
            note = copy.resolve('note', at=point)
            assert note.read(0, 3) == data
            for logical, physical, length, digest in note.extents():
                assert physical == offsets[digest]  # use the copy's extent map
```

`check_snapshot_readback` requires two distinct local aligned files opened
read-only. A compact source can export an aligned snapshot, but cannot serve
as this helper's source. The destination must be at serial zero with no suffix.
`max_length` includes the actual catalog. Reopen and refresh offsets after
repacking; matching content does not imply matching file offsets. Readback
does not authorize activation or removal of either file.


### Compare staging with fresh observations after export

This fixture controls both paths and has separate permission to export and
read. If export raises, the destination may already be visible. Preserve the
error and stop. Do not retry or overwrite. Independently authorize and verify
any visible file before observing it. Even a verified copy could predate the
attempt; matching content cannot establish who published it.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_attempt_staging import estimate_attempt_staging_maximum
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable
from ozma_sdk.ozmapack_snapshot_readback import check_snapshot_readback
from ozma_sdk.ozmapack_staging_divergence import diagnose_staging_divergence

with TemporaryDirectory() as tmp:
    src, dst = Path(tmp) / 'source', Path(tmp) / 'copy'
    pins, originals = [], {}
    with Package.create(src, package_id='demo', alignment=4096) as writer:
        for data in (b'old', b'new'):
            with writer.workspace(expected=writer.head) as w:
                rev = w.put('note', data)
            pins.append(Pin(writer.head, 'note', 'native', rev))
            originals[writer.resolve('note').root] = data  # independent fixture bytes
        head = writer.head
    with Package.open(src) as source:
        source.verify(expected=head)
        source.snapshot(dst, alignment=4096)  # any export error propagates

    with Package.open(src) as source, Package.open(dst) as copy:
        source.verify(expected=head)
        copy.verify(expected=head)
        check_snapshot_readback(source, copy, 'demo', expected_head=head,
            alignment=4096, max_blocks=2, max_bytes=6, max_length=2**20)
        old, new = originals
        for pin, key in zip(pins, (old, new), strict=True):
            note = copy.resolve(pin.resource, pin.representation, at=pin.generation)
            assert (note.revision, note.root) == (pin.revision, key)
            assert note.read(0, note.size) == originals[key]
        prior = (old, LeafPlan(3, ('east', 'west')))
        latest = (new, LeafPlan(3, ('north',)))
        attempts = [('east', 'e2'), ('west', 'w1'), ('north', 'n1')]
        inputs = dict(scope='demo', baseline_pins=pins[:1], current_pins=pins[1:],
            baseline_entries=[prior], union_entries=[prior, latest],
            baseline_attempts=[('east', 'e1'), ('west', 'w1')], union_attempts=attempts,
            max_blocks=2, max_edges=0, max_memberships=2,
            max_baseline_entries=1, max_baseline_locations=2, max_baseline_piece_bytes=6,
            max_union_entries=2, max_union_locations=3, max_union_piece_bytes=9,
            max_staged_locations=2, max_staged_bytes=6)
        estimate = estimate_attempt_staging_maximum(copy, 'demo', **inputs)
        assert (estimate.rotated, tuple(estimate.delta.fresh)) == (('east',), ('north',))
        assert (estimate.staged_locations, estimate.staged_bytes) == (2, 6)

        def readback(location, size):
            if location == 'east':
                raise Unavailable()  # authorized absence of the rotated copy
            if location == 'west':
                return PieceReadback(old, 'west', 'w0', b'old')  # unrelated stale ID
            return PieceReadback(new, 'north', 'n1', b'new')

        grants = {(old, 'east', 'e2'), (old, 'west', 'w1'), (new, 'north', 'n1')}
        view = diagnose_staging_divergence(copy, 'demo', **inputs, expected_head=head,
            authorize=originals.__contains__, original=lambda k, n: originals[k],
            authorize_target=lambda k, l, s: (k, l, s) in grants, readback=readback,
            max_reads=5, max_bytes=15)
        pending, = view.predicted_unconfirmed
        matched, = view.predicted_matched
        other, = view.unexpected_unconfirmed
        assert (pending.location, pending.outcome) == ('east', 'target_unavailable')
        assert (matched.location, matched.outcome) == ('north', 'matched')
        assert (other.location, other.outcome) == ('west', 'wrong_identity')
        assert pending.piece.length + other.piece.length == estimate.staged_bytes
        assert estimate.authority == view.authority == 'none'
```

The estimate and the two observed gaps both total six bytes, but only `east`
is common to both sets. `north` already matches, and `west` was unchanged in
the declarations. The diagnostic recomputes the estimate from the same inputs
and checks fresh responses. Keep files and grants stable. Neither result
authorizes replacement, repair, retirement or activation.

### Compare cache settings with retained protection plans

Can a warm read avoid the provider while keeping every revision protected?
Try bypass first, then admission, with the same 4,099-byte cache. Each trial
gets a fresh reader. Both settings use the same open preview and plan tuple
for each layout. The unchanged stream conversion repeats its baseline pin.

```python
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_batch_comparison import Context, Costs, Measurement
from ozma_sdk.ozmapack_dependencies import Pin, dependencies
from ozma_sdk.ozmapack_file_ceiling import AlignedEvidence, FileCeiling
from ozma_sdk.ozmapack_file_growth import measure_file_growth
from ozma_sdk.ozmapack_preview_identity import PreviewManifest
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_verified_cache import (
    EditBudget, compare_verified_cache, compare_verified_cache_edits,
)
from ozma_sdk.ozmapack_verified_comparison import Preview, TrustedOption, TrustedSelection

def tag(text):
    return sha256(text.encode()).hexdigest()

def point(pack):
    return Pin(pack.head, 'note', 'native', pack.resolve('note').revision)

def measure(path, store, retained, ctx, admit):
    calls = []
    def fetch(key):
        calls.append(len(store[key]))
        return store[key]

    with Package.open(path, blocks=fetch) as reader:
        def scan():
            calls.clear()
            data = reader.resolve('note').read(0, 8195)
            assert data == b'a' * 8192 + b'END'
            return len(calls), sum(calls)

        cold = scan()
        reader.enable_block_cache(max_bytes=ctx.capacity, authorize=store.__contains__,
                                  admit=lambda key, size: admit)
        scan()  # prime before measuring warm traffic
        warm = scan()
        return Costs(retained, *cold, *warm, reader.block_cache_peak_bytes())

with TemporaryDirectory() as tmp, ExitStack() as stack:
    base = Path(tmp) / 'source'
    with Package.create(base, package_id='demo') as p:
        with p.workspace(expected=p.head) as w:
            w.put('note', b'a' * 8192 + b'end')
        old = point(p)
    source = stack.enter_context(Package.open(base))
    root = source.resolve('note').root
    baseline = ((root, LeafPlan(8195, ('original',))),)
    contexts = tuple(Context('demo', old.generation, (old,), tag('edit tail; cold, prime, warm'),
                             tag('present leaves'), tag('one copy per digest'), tag(s), 4099)
                     for s in ('bypass', 'admit'))
    options, views = [[], []], [[], []]
    grants = {}  # synthetic read grants for these local previews only
    for layout in ('stream', 'paged'):
        path, thin = Path(tmp) / layout, Path(tmp) / (layout + '-thin')
        source.snapshot(path)
        store = {}
        with Package.open(path, writable=True) as p:
            if layout == 'paged':
                with p.workspace(expected=old.generation) as w:
                    w.relayout('note', layout=layout, expected=old.revision, max_bytes=8195)
            mid = point(p)
            with p.workspace(expected=mid.generation) as w:
                w.patch('note', 8192, b'END', expected=mid.revision)
            pins = (old, mid, point(p))
            p.thin(thin, publish=store.__setitem__)

        live = stack.enter_context(Package.open(path))
        tree = dependencies(live, pins)
        retained = sum(b.block_bytes for b in tree.blocks.values())
        plans = baseline + tuple((k, LeafPlan(b.logical_bytes, (k,)))
                                 for k, b in tree.blocks.items() if not b.height and k != root)
        ids = tuple(map(tag, ('baseline', 'conversion', 'edit')))
        for i, ctx in enumerate(contexts):
            costs = measure(thin, store, retained, ctx, ctx.cache == tag('admit'))
            sample = Measurement(ctx, (layout,), (tree.roots[1],), costs)
            manifest = PreviewManifest(ctx, (layout,), live.head, pins, tree.roots, ids)
            option = TrustedOption(manifest, sample, plans)
            view = Preview(live, sample, tuple(zip(pins, ids)))
            options[i].append(option)
            views[i].append(view)
            grants[ctx.cache, layout] = (ctx, option, view)

    def confirm(ctx, option, view):
        layout, = option.manifest.layouts
        return grants.get((ctx.cache, layout)) == (ctx, option, view)

    matrix = dict(contexts=contexts,
        selections=tuple(TrustedSelection('demo', baseline, tuple(row)) for row in options),
        previews=tuple(map(tuple, views)), baseline=baseline, scope='demo',
        ceilings={'warm_calls': 0}, max_staging=4102, max_final=12297,
        max_bytes=100000, max_blocks=512, max_operations=1024, max_new_bytes=100000,
        max_positions=64, max_inventory_blocks=256, max_edges=512, max_memberships=256,
        max_entries=64, max_locations=64, max_piece_bytes=200000)
    result = compare_verified_cache(source, confirm=confirm, **matrix)
    assert result.outcome == 'complete' and result.authority == 'none'
    feasible, = result.frontier
    assert feasible.batch.measurement == options[1][1].measurement  # admit, paged
    assert source.head == old.generation
    assert (feasible.staging, feasible.final) == (4102, 12297)

    # One committed three-byte patch after conversion, for both layouts.
    def confirm_edit(ctx, option, view, sizes):
        return sizes == (3,) and confirm(ctx, option, view)

    def with_edits(limit, files=None, attest=confirm_edit):
        return compare_verified_cache_edits(source, **matrix, request_sizes=(3,),
            file_ceiling=files, confirm=attest,
            edit_budget=EditBudget(steps=2, requested_bytes=6, changes=6, blocks=32,
                                   payload_bytes=40000, edges=32, memberships=64),
            max_edit_bytes=limit)

    edited = with_edits(234)  # three leaf bytes plus 231 serialized branch bytes
    assert edited.outcome == 'complete' and edited.authority == 'none'
    assert edited.frontier[0].edits.requested_bytes == 3
    tighter = with_edits(233)
    assert tighter.outcome == 'infeasible'

    # One separately verified snapshot per live preview, shared across cache settings.
    trusted = {}
    for view in views[0]:
        layout, = view.measurement.layouts
        live = view.pack
        dest = live.path.with_suffix('.aligned')
        live.snapshot(dest, alignment=4096)
        copy = stack.enter_context(Package.open(dest))
        copy.verify(expected=live.head)
        growth = measure_file_growth(copy, 'demo', expected_head=live.head, previous=(),
                                     max_blocks=32, max_catalog_bytes=1 << 20)
        assert growth.point.serial == 0 and growth.suffix == 0
        trusted[layout] = AlignedEvidence(copy, (growth.point,))

    def confirm_file(ctx, option, view, sizes, evidence):
        layout, = option.manifest.layouts
        return confirm_edit(ctx, option, view, sizes) and trusted.get(layout) is evidence

    def bounded(length):
        files = FileCeiling(alignment=4096, max_length=length, evidence=tuple(trusted.values()),
                            max_points=2, max_catalog_bytes=2 << 20, max_blocks=64,
                            max_payload_bytes=40000, max_rows=64)
        return with_edits(234, files, confirm_file)

    paged_length = trusted['paged'].pack.path.stat().st_size
    fits, short = bounded(paged_length), bounded(paged_length - 1)
    assert fits.outcome == 'complete' and fits.frontier[0].growth.file_length == paged_length
    assert short.outcome == 'infeasible' and short.rows[3].excluded_by == ('file_length',)
    assert fits.authority == short.authority == 'none'
```

Only paged admission fits. The repeated page and edited tail occupy 4,099
cache bytes. Staging also covers the old three-byte tail; the final plan
keeps the original 8,195-byte stream leaf. The source remains unchanged.

The ninth axis counts new retained leaf and branch bytes after conversion.
`max_edit_bytes` filters each row. `EditBudget` bounds the work of measuring
all layouts, including history, and is split equally among them. Confirm the
requested byte count for each committed edit generation independently.

`FileCeiling` filters the same nine axes using observed file length. Supply
evidence in layout order, including the current checkpoint. Each fresh repack
starts at serial zero. Here the synthetic read grant binds each preview to its
own verified snapshot. Neither result authorizes execution.

This fixture controls its inputs. In production, authorize access before
opening files, establish trusted plans and measurements independently, and
confirm live grants for every cell, including excluded rows, before and after
evaluation. The comparison cannot activate a cache or approve a conversion.

### Compare a fixed cache with a policy change

This synthetic example models two 4 KiB leaves, each served by one complete
replica. A policy retains only its named leaf. Each phase reads one leaf
three times and the other once. Keeping A across both phases saves a refill
on the last read. Switching to B saves two reads of B but loses that hit.
Each new handle also requires two local projections.

```python
from hashlib import sha256
from ozma_sdk.ozmapack_schedule_comparison import Pass
from ozma_sdk.ozmapack_switch_comparison import Costs, Receipt, Request, Run, compare_switches

def tag(label):
    return sha256(label.encode()).hexdigest()

a, b = tag('retain A'), tag('retain B')
identity = tag('AAAB then BBBA'), tag('two pinned 4 KiB replicas'), tag('epoch 1')
policies = ((a, a), (a, b))

def interval(start, stop, policy, calls):
    label = f'{start}:{stop}:{policy}'
    trial = tag('trial:' + label)
    reads = 4 * (stop - start)
    cold = Pass(-1, reads, reads * 4096, 0, True, trial, 0)
    fill = Pass(0, calls, calls * 4096, 0, True, trial, reads - calls)
    return Run(start, stop, policy, tag('handle:' + label), cold, fill,
               calls, calls * 4096, 8192, 8192)

fixed = Receipt(*identity, (interval(0, 2, a, 5),))
changed = Receipt(*identity, (interval(0, 1, a, 2), interval(1, 2, b, 2)))
fixtures = (fixed, changed)

def compare(projection_limit):
    limits = Costs(5, 20480, 5, 20480, projection_limit, 2)
    request = Request(*identity, ((4, 16384),) * 2, policies, 8192, limits)
    def confirm(stage, candidate, evidence):
        return (stage in ('start', 'release') and candidate == request
                and evidence == fixtures)
    return compare_switches(request, fixtures, confirm=confirm)

both = compare(32768)
assert both.frontier == both.rows
assert [r.costs.provider_calls for r in both.rows] == [5, 4]
limited = compare(32767)
assert limited.frontier == (limited.rows[0],)
assert limited.rows[1].excluded_by == ('projection_bytes',)
assert both.authority == limited.authority == 'none'
```

The fixture checks equality with scripted records. In a live comparison,
independently verify the trace, all historical owners, grants, exact admission
decisions, handle lifetimes and measurements at both checks. Equal counters
cannot prove that a handle stayed open or a policy was applied.

### Observe outstanding copies after an interruption

Check `all_matched` to confirm every declared target at its read time.
`complete` means every target was observed, including misses and conflicts.
On a complete report, `unconfirmed_count` counts distinct targets that did
not match. A missing empty copy and a stale empty parity piece contribute
two unconfirmed targets and zero outstanding bytes.
Keep the original independent of the targets and include unwritten attempts.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable
from ozma_sdk.ozmapack_recovery_accounting import account_recovery

with TemporaryDirectory() as tmp:
    path = Path(tmp) / 'demo'
    original = b'blue'
    with Package.create(path, package_id='demo') as writer:
        with writer.workspace(expected=writer.head) as w:
            rev = w.put('note', original, layout='stream')
        pin = Pin(writer.head, 'note', 'native', rev)
        key = writer.resolve('note').root  # one short stream leaf

    attempts = (('east', 'e1'), ('west', 'w1'), ('north', 'n2'))
    plan = LeafPlan(4, ('east', 'west', 'north'))
    targets = {'east': PieceReadback(key, 'east', 'e1', b'blue'),
               'north': PieceReadback(key, 'north', 'n1', b'blue')}

    def readback(location, size):
        if location not in targets:
            raise Unavailable()  # authorized absence only
        return targets[location]

    with Package.open(path) as pack:
        def observe():
            return account_recovery(pack, 'demo', [pin], [(key, plan)],
                expected_head=pin.generation, scope='demo', attempts=attempts,
                authorize=lambda k: k == key, original=lambda k, n: original,
                authorize_target=lambda k, loc, stage: k == key and (loc, stage) in attempts,
                readback=readback, max_reads=4, max_bytes=16,
                max_blocks=1, max_edges=0, max_memberships=1)

        first = observe()
        assert first.complete and first.outstanding_bytes == 8
        assert not first.all_matched and first.unconfirmed_count == 2
        assert (first.confirmed_bytes, first.missing_bytes, first.conflicting_bytes) == (4, 4, 4)
        # Simulate a later external observation: west is now present, north is still stale.
        targets['west'] = PieceReadback(key, 'west', 'w1', b'blue')
        later = observe()
        assert later.complete and later.outstanding_bytes == 4
        assert not later.all_matched and later.unconfirmed_count == 1
        assert first.authority == later.authority == 'none'
```

Use fresh, uncached reads and live grants. Propagate denial and transport
errors. An incomplete report has `all_matched == False` and withholds the
target rows. Its `unconfirmed_count` and byte totals are `None`.
Neither observation authorizes a retry, replacement or deletion.

### Check whether historical copies survive a named site loss

`assess_tiers` models complete replicas. Here the pins and reads are local;
the sites, approval, clock and attempt observations are synthetic fixtures.
The old west copy has the right bytes but a stale attempt ID, so it cannot
support the expected attempt. Losing east leaves only the current pin supported.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_recovery_tiers import Component, Copy, Owner, Selection, assess_tiers

with TemporaryDirectory() as tmp:
    with Package.create(Path(tmp) / 'demo', package_id='demo') as pack:
        pins, keys = [], []
        for data in (b'old', b'new'):
            with pack.workspace(expected=pack.head) as w:
                rev = w.put('note', data, layout='stream')
            pins.append(Pin(pack.head, 'note', 'native', rev))
            keys.append(pack.resolve('note').root)  # one leaf per revision
        for pin, data in zip(pins, (b'old', b'new')):
            note = pack.resolve('note', at=pin.generation)
            assert note.revision == pin.revision and note.read(0, len(data)) == data

def replicas(key, west='supported'):
    return Component(key, (Copy(key + '-E', ('east',), 'supported'),
                           Copy(key + '-W', ('west',), west)))

owners = (Owner('old', pins[0], (keys[0],), 0, (('east',),)),
          Owner('new', pins[1], (keys[1],), 0, ()))
expected, observed = 'west-2', 'west-1'
west = 'supported' if observed == expected else 'unavailable'
selection = Selection('demo', pins[1].generation, 'fixture', 'epoch-1', 10, 20,
                      replicas('manifest'), replicas('catalog'),
                      (replicas(keys[0], west), replicas(keys[1])), owners)

# Independent fixture: bind the exact expected roster, states and time.
roster = tuple(Component(k, (Copy(k + '-E', ('east',), 'supported'),
                             Copy(k + '-W', ('west',), state)))
               for k, state in (('manifest', 'supported'), ('catalog', 'supported'),
                                (keys[0], 'unavailable'), (keys[1], 'supported')))
trusted = Selection('demo', pins[1].generation, 'fixture', 'epoch-1', 10, 20,
                    roster[0], roster[1], roster[2:],
                    (Owner('old', pins[0], (keys[0],), 0, (('east',),)),
                     Owner('new', pins[1], (keys[1],), 0, ())))

def confirm(stage, candidate, now):
    return stage in ('start', 'release') and now == 12 and candidate == trusted

tiers = assess_tiers(selection, now=12, confirm=confirm)
healthy, lost = tiers.cases
assert (tiers.outcome, tiers.authority) == ('complete', 'none')
assert healthy.history == 'supported' and healthy.pins == ('supported', 'supported')
assert lost.losses == ('east',) and lost.named_owners == (0,)
assert lost.history == 'unavailable' and lost.pins == ('unavailable', 'supported')
```

Only the old owner requested this loss. `complete` describes the assessment;
check each requested case for support. The evaluator performs no reads or
repairs. Use independently approved bindings, current observations and all
shared dependencies in real assessments. Keep unknown evidence `incomplete`.

### Bound an uncached range across repeated pages

Read the last byte of one page and the first byte of its identical neighbour.
The thin catalog has one distinct leaf, but the reader visits it twice.
Each visit tries the missing copy before fetching the full fallback page.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_attempt_range import read_attempt_range
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_range_trace import measure_range_trace
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable

with TemporaryDirectory() as tmp:
    thin = Path(tmp) / 'thin'
    store = {}
    with Package.create(Path(tmp) / 'source', package_id='demo') as source:
        page = b'A' + bytes(4094) + b'Z'
        with source.workspace(expected=source.head) as w:
            rev = w.put('pair', page * 2, layout='paged')
        pin = Pin(source.head, 'pair', 'native', rev)
        source.thin(thin, publish=store.__setitem__)

    key, = store
    plan = LeafPlan(4096, ('east', 'west'))
    attempts = (('east', 'e1'), ('west', 'w1'))
    # Synthetic target record. In production read identity and bytes together
    # from the target on each call; never fill in the expected attempt ID.
    targets = {'west': (key, 'west', 'w1', store[key])}
    calls = []
    def readback(location, size):
        calls.append((location, size))
        if location not in targets:
            raise Unavailable()  # authorized absence
        return PieceReadback(*targets[location])

    with Package.open(thin) as pack:  # no installed provider or cache
        def read(fetches, budget):
            calls.clear()
            return read_attempt_range(pack, 'demo', pin, 4095, 2,
                authorize=store.__contains__, select=lambda k: (plan, attempts),
                authorize_target=lambda k, loc, stage: k == key and (loc, stage) in attempts,
                readback=readback, max_fetches=2, max_bytes=8192,
                max_total_fetches=fetches, max_total_bytes=budget)

        exact = read(4, 16384)
        assert exact.data == b'ZA' and exact.leaf_visits == 2
        assert (exact.attempts, exact.requested_bytes) == (4, 16384)
        assert calls == [('east', 4096), ('west', 4096)] * 2
        failures = []
        for limits in ((3, 16384), (4, 16383)):
            partial = None
            try:
                partial = read(*limits)
            except ValueError as error:
                assert partial is None and len(calls) == 3
                failures.append(str(error))
            else:
                raise AssertionError('expected range budget exhaustion')

        # Keep the same pin, grants and replicas for both traces.
        demands = ((pin, 0, 1), (pin, 4095, 2), (pin, 8191, 1))
        def trace(per_range, total):
            return measure_range_trace(pack, 'demo', demands, expected_head=pin.generation,
                authorize=lambda p, k: (p, k) == (pin, key),
                select=lambda p, k: (plan, attempts),
                authorize_target=lambda p, k, loc, stage:
                    (p, k) == (pin, key) and (loc, stage) in attempts,
                readback=lambda p, loc, n: readback(loc, n),
                max_fetches=2, max_bytes=8192, max_range_fetches=per_range,
                max_range_bytes=16384, max_trace_fetches=total, max_trace_bytes=32768)

        failed, incomplete = trace(3, 8), trace(4, 5)
        assert (failed.outcome, incomplete.outcome) == ('failed', 'incomplete')
        for report in (failed, incomplete):
            assert (report.attempts, report.requested_bytes) == (5, 20480)
            assert report.samples[1].verified_bytes is None and report.unobserved == 1
```

`read_attempt_range` clips at EOF. A zero-length or past-end read returns
empty bytes without invoking leaf or target grants. Authorize the catalog
and selection separately and check the returned length if you need an exact
range. Trace demands must be positive and fully in bounds.

The cumulative limits reset per range call. A failed call can perform reads
but returns no partial result. Keep grants live and bound callback work.

Both traces verify the first byte, then stop before the second range's last
fetch. The range limit produces `failed`; the shared trace limit produces
`incomplete`. Both charge the same five requests, including three misses.
The final demand is unobserved. Traces return diagnostics without payload.

### Track file length across publications and repacks

For ordinary aligned writes, keep one trusted checkpoint per publication,
starting at serial zero. Reopen the stable file read-only and verify its
logical head before measuring. A logical repack keeps history but starts a
new checkpoint sequence, even at the same alignment.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk import Package
from ozma_sdk.ozmapack_file_growth import measure_file_growth

def observe(path, head, previous):
    with Package.open(path) as pack:
        pack.verify(expected=head)
        return measure_file_growth(pack, 'demo', expected_head=head, previous=previous,
                                   max_blocks=16, max_catalog_bytes=1 << 20)

with TemporaryDirectory() as tmp:
    src, dst = Path(tmp) / 'source', Path(tmp) / 'copy'
    # Only the fixture setup writes files. Measurement grants no permissions.
    with Package.create(src, package_id='demo', alignment=4096) as pack:
        initial = pack.head
    start = observe(src, initial, ())
    with Package.open(src, writable=True) as pack:
        with pack.workspace(expected=initial) as w:
            w.put('note', b'old')
        head = pack.head
    published = observe(src, head, (start.point,))
    assert published.superseded_catalogs == start.point.length

    with Package.open(src) as pack:
        pack.snapshot(dst)  # separately authorized fixture export
    fresh = observe(dst, head, ())
    assert fresh.point.serial == 0 and fresh.superseded_catalogs == 0
    assert fresh.added_bytes == fresh.retained_bytes == 3
    with Package.open(dst, writable=True) as pack:
        with pack.workspace(expected=head) as w:
            w.put('note', b'new')
        next_head = pack.head
    later = observe(dst, next_head, (fresh.point,))
    assert later.point.serial == 1 and later.superseded_catalogs == fresh.point.length
    assert later.file_length == dst.stat().st_size
```

Pass all earlier points from that file in order. Record each publication once.
After a write error, reopen read-only and verify the visible head and serial
before another write. A new publication may already be visible.
`added_bytes` is part of retained payload. The file also includes reserved
slots, gaps, catalogs and any trailing suffix.
These lengths do not measure disk allocation. Exclude reflinks and imported ranges.

## Repository context and inference

- [`repository_context`](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/profiles/repository-context.md): packaged
  native `repository-context/draft-1` service declaration, v1 validation, and
  a pinned loopback HTTPS client for the `taskContext` operation.
- [`inference_contract`](https://github.com/ozmalabs/ozma-sdk/blob/main/docs/graph-only-inference.md): shared graph-only inference validators and wire
  artifacts. No inference transport, authorization, or dispatch is implemented
  by this package.

```python
from ozma_sdk.repository_context import RepositoryContextClient

client = RepositoryContextClient(
    "https://127.0.0.1:8765", token=local_grant,
    certificate_sha256=provider_pin, repository_id=checkout_root,
)
context = client.task_context("find the retry loop", budget_tokens=800)
if context["ok"]:
    for item in context["items"]:
        print(item["snippet"]["path"])
```

To qualify a local provider checkout, use separate environments so the SDK
consumer cannot import Ozagia. Run from the SDK root (POSIX):

```sh
python3.12 -m venv /path/to/sdk-env
python3.12 -m venv /path/to/provider-env
/path/to/sdk-env/bin/python -m pip install ./python 'jsonschema>=4.22,<5'
/path/to/provider-env/bin/python -m pip install /path/to/ozagia
OZAGIA_PYTHON=/path/to/provider-env/bin/python /path/to/sdk-env/bin/python \
  -m unittest discover -s conformance/suites/core -p test_repository_context.py -v
```
