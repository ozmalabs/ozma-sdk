# Ozma SDK for Python

Install from a pinned SDK checkout (`python -m pip install ./python` from the
SDK root). No runtime dependencies are required.
The Python package has not yet been published to a package index.

## OzmaPack

Choose a layout per resource: `stream` uses 64 KiB leaves for sequential
access, `paged` uses 4 KiB pages for small edits and sparse writes, and
`grouped` uses 16 KiB leaves for plain bytes. Grouped append checks the
input tree and refuses more than 8,192 distinct nodes or 65,536 child slots.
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
