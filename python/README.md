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
