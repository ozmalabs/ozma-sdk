# OzmaPack 1 — portable resources and changes (.ozma)

Status: experimental interoperability profile. The extension is advisory.
OzmaDS owns information, OzmaDelta owns change, OzmaFS owns projections.
Repositories, seed libraries, documents and project histories are content
profiles. No path, checkout, provider installation or agent is required.

## Design review

| Source reviewed | Useful property | Decision |
|---|---|---|
| [SQLite file format](https://sqlite.org/fileformat2.html) and [atomic commit](https://sqlite.org/atomiccommit.html) | Portable binary pages, overflow cells, B-trees, transactions | Use as the physical format. Publish closed single-file snapshots; DELETE rollback journal during local writes. |
| [Git pack](https://git-scm.com/docs/gitformat-pack) | Deduplication, separately indexed objects, delta bases | Deduplicate chunks. Avoid unbounded delta chains for reads. |
| [CARv2](https://ipld.io/specs/transport/car/carv2/) | Addressed blocks and optional indexes | Require indexed lookup and separate logical IDs from block digests. |
| [PMTiles v3](https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md) | Directory hierarchy for range reads | Use bounded fan-out trees with subtree byte lengths. HTTP mounting requires a range-capable VFS. |
| [Parquet](https://parquet.apache.org/docs/file-format/) | Independently locatable column chunks | Keep columnar payloads as resources. Column scanning alone cannot supply change semantics. |
| [Zarr v3](https://zarr-specs.readthedocs.io/en/latest/v3/core/index.html) | Chunked typed arrays | Keep typed metadata separate from byte spans. Do not prescribe a single application schema. |

An append-only custom footer would simplify object-store writes but require
independent locking, torn-write recovery, index and compaction implementations.
SQLite overwrites physical pages, so generations use immutable logical roots.
All local writers must cooperate with SQLite locking. Never copy a live file
or distribute a hot journal. Use the snapshot operation. No network filesystem
locking claim. Logical identities are deterministic for identical ordered input,
resource tree layout and package ID; SQLite page layout is not canonical.

## Per-resource layouts in the Python writer

One generation can combine a sequential resource and a frequently edited one:

```python
with pack.workspace(expected=pack.head) as writer:
    writer.put('video', video_stream)  # layout='stream' by default
    writer.put('index', index_bytes, layout='paged')
    writer.put('log', b'first entry', layout='grouped')
```

`stream` keeps the original 64 KiB leaves. `paged` groups up to sixteen
4 KiB leaves under each 64 KiB region. The extra branches increase lookup
work during scans but let a small patch share untouched pages with older
generations. A patch or clone preserves the existing tree. A replacement
selects its layout again; the same bytes in a different tree can produce a
different revision. Empty resources share the standard empty leaf.

`grouped` is opt-in for plain `bytes` without codecs or reflink import. Each
nonempty 64 KiB region groups up to four 16 KiB leaves, including a branch
for a single short leaf. Pack regions with fanout 64 as for `paged`, then
add one single-child root above the entire nonempty tree. Only the last
child at each level may be short. For any nonzero size this puts the root
one level above `paged` and two above `stream`. Older SDK appenders that
check canonical height reject either old layout on this tree, even for an
exact capacity or a short tail. Each distinct outer root costs one extra
branch and a lookup. No new layout tag is stored on disk.

These are v1 tree shapes. Readers follow child lengths without a new format
flag. Paged writes require plain data and reject codecs, framed resources
and reflink import. The layout controls logical block boundaries only;
physical storage costs also depend on deduplication, alignment and journaling.

For a resource of kind `bytes`, `writer.append(key, data, layout='paged',
expected=revision)` extends the current revision and returns its replacement
revision. Supply the original layout explicitly (`stream`, `paged` or `grouped`) and
1 byte through 8 MiB of `bytes` per call. The first append to an empty
resource chooses the layout. As with `patch`, stage only one change to a
given binding per workspace.

Append shares completed subtrees, fills a short final leaf and builds new
branches along the right edge. Stream and paged append inspect only that
edge. Grouped append first validates all distinct input branches locally,
including completed groups. It refuses incompatible or over-budget trees
(8192 distinct nodes, 65536 child slots), even when readable. `put` and
`relayout` can produce larger trees; append can also grow beyond these
input limits. Verify an untrusted package separately before editing it.
An append to a short stream may still rewrite the entire short leaf.

### Inspect a pinned tree before editing

For an optional read-only shape check, supply an independently trusted
package ID and an exact committed `Pin` for a plain `bytes` representation:

```python
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import check_layout

pin = Pin(point, 'asset', 'raw', revision)
result = check_layout(pack, package_id, pin)
print(result.compatible, result.nodes, result.branches, result.edges)
```

`compatible` contains every matching **stock shape**. An empty leaf fits
`('stream', 'paged', 'grouped')`. A short ungrouped leaf fits `('stream',)`;
a single short page under a branch fits `('paged',)`. Other writers can
produce exactly the same short group. There is no recorded page-size tag,
so a match cannot identify the writer or the intended future layout.
`()` means no canonical shape fits, even if the v1 tree is readable.

The checker examines every distinct branch, including complete groups away
from the right edge. It checks each layout's root height, child lengths, full
non-final children and short tails at each level. A repeated digest must
have the same size and height. Limits `max_nodes=8192` (including leaf IDs)
and `max_edges=65536` (child slots across distinct branches) may be lowered.
Exhausted limits and invalid branch records raise errors; no partial result
is returned. Use a stable local catalog outside an active workspace. External
block resolvers and provider-backed volumes are refused.

The check reads and validates branch records, **not leaf payloads**. A
missing or corrupt leaf can still match the geometry. Verify package history
and content separately with `pack.verify(expected=trusted_head)`. A historical
match applies only to that pin. Keep generation and revision preconditions
on edits. This helper never changes append behavior or authorizes a write.

If a readable mixed-width tree matches no layout, a caller can choose
an explicit target and byte limit for `relayout` below. Check the new pin
before further edits. Conversion leaves the historical tree unchanged.

### Estimate ordinary append work

For a trusted, verified local source, estimate the cost of extending a
committed binding before opening a workspace:

```python
from ozma_sdk.ozmapack_append_estimate import estimate_append

cost = estimate_append(pack, package_id, pin, layout='paged',
                       length=len(data), max_edges=1024)
source_slots = cost.preflight_slots + cost.writer_edges
tail_bytes = cost.writer_leaf_bytes
```

`max_edges` (0–65,536) limits only the estimate's branch decoding.
`writer_edges` includes the ordinary writer's geometry check and tail
traversal. Grouped append checks the entire source and rereads its wrapper.
Stream and paged append follow incomplete right-edge ancestors, so a
successful estimate cannot certify the layout of completed subtrees.

The estimate reads no leaf payload. The predicted tail bytes exclude
content-dependent comparisons when storing duplicate output. Keep the
package stable, check the head and revision at write time, and account for
storage and I/O separately. These predictions depend on the traversal of
`Workspace.append`; the checked helpers below perform different checks.

To enforce both predicted source costs on a local package, use
`Workspace.bounded_append` with the same pin, layout and byte count:

```python
with pack.workspace(expected=pin.generation) as w:
    revision = w.bounded_append(pin.resource, data, rep=pin.representation,
        layout=cost.layout, expected=pin.revision,
        max_edges=cost.writer_edges, max_leaf_bytes=cost.writer_leaf_bytes)
```

Both limits are nonnegative integers per edit. The writer checks child
slots before decoding each branch and the old tail size before loading
that leaf. Grouped inspection keeps its own 8,192-node and 65,536-slot
ceilings. The total writer allowance also covers the wrapper and repeated
tail reads, so it can exceed 65,536. Charge the estimate separately.
A source budget refusal precedes block storage for this edit. Let it
escape the workspace to roll back earlier edits in the same batch.
Raw branch reads and scans, output comparisons and storage remain separate.

### Limit comparisons against existing output blocks

`bounded_append` and all nine bounded sparse methods accept independent
keyword arguments `max_comparisons` and `max_comparison_bytes`. Each is a
nonnegative integer per edit. Omitting either or passing `None` leaves that
dimension uncapped. These limits apply when an emitted block already exists.
The writer charges one comparison and the stored payload length before
loading the payload for equality checking. A hit on an empty leaf costs one
comparison and zero bytes. A branch costs its serialized length. New blocks
consume neither allowance, but later emissions of the same block count each
time, even within the same edit or workspace.

For example, `max_comparisons=0` refuses the first hit, while
`max_comparison_bytes=0` still permits empty hits. Equal-length edits can
produce different hits, so source estimates cannot predict these costs.
The limits exclude metadata lookups, hashing, source reads, new stores and
physical I/O. A refusal can follow earlier stores. Let it escape the
workspace to roll back the batch.

### Limit new output blocks

`bounded_append` and the nine bounded sparse methods also accept independent
`max_new_blocks` and `max_new_bytes` limits. Each is a nonnegative integer
per edit. Omitting a limit or passing `None` leaves it uncapped. On a catalog
miss, the writer charges one block and the raw length of the prepared leaf
or serialized branch before inserting it or writing to an aligned volume.
An empty new leaf costs one block and zero bytes. A later hit on that same
leaf uses only the comparison allowances, even within the same workspace.

For example, `max_new_blocks=0` allows reuse of existing blocks but refuses
the first new block. `max_new_bytes=0` still permits a new empty leaf.
Neither limit covers alignment padding, catalog growth or physical I/O.
A refusal can follow earlier stores. Let it escape the workspace to roll
back the batch. An aligned file may retain an unpublished suffix until the
next workspace starts.

### Record the outputs of a published edit

`publish_traced_edit` changes a trusted, exclusively held local package.
Use a disposable reference copy for experiments. It opens its own workspace,
validates the package and pinned binding, then publishes one bounded edit.
For example, given a writable `pack` and an independently checked `pin`:

```python
from ozma_sdk.ozmapack_output_comparison import Edit, Limits
from ozma_sdk.ozmapack_output_trace import TraceRequest, publish_traced_edit

request = TraceRequest(pack.id, pin, 'paged', 'append', (b'next',),
                       Limits(128, 1048576, 128, 1048576),
                       max_edges=65536, max_leaf_bytes=65536)
trace = publish_traced_edit(pack, request, max_emissions=256)
edit = Edit(logical_edit_id, trace.before.generation, trace.after.generation,
            trace.outputs)
```

Supply the positioned `logical_edit_id` independently across layouts. The
trace fingerprint binds the specific request and limits. It cannot establish
the physical source, permission, completeness or equivalence across layouts.
Retain these details separately and verify the resulting content before use.

Use `append` with `(data,)`, `sparse_write` with `(offset, data)`, `punch`
with `(offset, length)` or `truncate` with `(size,)`. Supply plain nonempty
bytes up to 8 MiB for data. Sparse requests also require `max_nodes` and
`max_rebuild_edges`. All four output limits are required. The helper accepts
`max_emissions` from 0 through 4,096 and an optional aligned `max_file_bytes`.
An empty trace can describe a real publication. An empty block uses one slot.
Exhausting the trace capacity aborts the edit before the next record is stored.

`trace.output_cost` reports the actual charges in a `Limits` value, including
every repeated comparison. These counts and raw bytes exclude file padding
and catalog publication. For a measured aligned file, `FileGrowth.published_end`
gives the committed length; `file_length` also includes any unpublished suffix.

Only successful workspace exit returns a trace. An exception can occur after
publication. Reopen and verify the current head and binding before considering
a retry. Never substitute an empty trace for missing evidence.

If another writer has since advanced the head, check the retained history
for the expected generation and revision. A later reversion can restore the
original revision while retaining the intervening edit. Even a matching
generation cannot identify which caller published it: another writer can
make the same change against the same parent. Use independent evidence for
attribution. History alone cannot reconstruct a lost output trace.

### Compare recorded output histories

Use `compare_output_histories` to ask which layouts could finish the same
ordered edits under the four output limits above. Supply complete successful
reference runs, one publication per edit, with retained blocks and no
intervening writes. Record every emitted block in writer order. `new=True`
charges a new record; `False` charges a comparison, including repeated hits.
Use raw leaf or serialized branch lengths. All four inclusive limits reset
at each edit. Count is checked before bytes for the same record.

Here a one-byte edit reuses a leaf and a branch in both layouts. With a
16 KiB comparison budget, grouped fits the leaf but refuses the 312-byte
branch. Paged fits both hits. The example uses synthetic identifiers and
a fixed test roster in place of independent production evidence.

```python
from hashlib import sha256
from ozma_sdk.ozmapack_output_comparison import (
    Edit, Emission, Limits, Receipt, Request, compare_output_histories)

def tag(label):
    return sha256(label.encode()).hexdigest()

def recording(layout, hits, stores):
    outputs = tuple(Emission(tag(f'{layout}-{i}'), i >= len(hits), size)
                    for i, size in enumerate(hits + stores))
    edit = Edit(tag('1:patch'), tag(layout + ':before'), tag(layout + ':after'), outputs)
    return Receipt(tag('demo'), layout, tag(layout + ':trace'), (edit,))

request = Request(tag('demo'), (tag('1:patch'),), ('grouped', 'paged'),
                  Limits(max_comparisons=2, max_comparison_bytes=16384,
                         max_new_blocks=2, max_new_bytes=325))
receipts = (recording('grouped', (16384, 312), (237, 88)),
            recording('paged', (4096, 1196), (237,)))

def confirm(stage, q, rows):
    expected = Request(tag('demo'), (tag('1:patch'),), ('grouped', 'paged'),
                       Limits(2, 16384, 2, 325))
    return (stage in ('start', 'release') and q == expected and
            rows == (recording('grouped', (16384, 312), (237, 88)),
                     recording('paged', (4096, 1196), (237,))))

report = compare_output_histories(request, receipts, confirm=confirm)
assert (report.outcome, report.authority) == ('complete', 'none')
grouped, paged = report.rows
assert (grouped.completed, grouped.first_refusal, grouped.emission,
        grouped.limit) == (0, 1, 2, 'max_comparison_bytes')
assert paged.completed == 1 and paged.first_refusal is None
```

Use tuples in request order: 2–3 distinct layouts, 1–128 edits, at most
4,096 emissions per edit and 65,536 across all receipts. Supply limits as
integers from 0 through `2**63 - 1` and raw record sizes from 0 through 65,536.
Only the empty leaf has size zero. A shared key must have the same size across
layouts, though its presence can differ. Use 64-character lowercase
hex digests. Bind the common baseline, writer semantics, permissions and
observation context in `scope`. Give each edit a distinct identity binding
its position, inputs and result. Keep each layout's own generation chain,
block keys and distinct recording provenance. Bind the storage mode and
physical source separately: generation IDs can match across compact and
aligned packages. At `start` and `release`,
`confirm` must independently check the exact request, full evidence, source
eligibility and current grants. Return literal `True` only on success.
Digests and totals alone cannot establish completeness or emission order.

`complete` means at least one layout fits; `infeasible` means none fits.
Both return rows in request order. `completed` counts the eligible prefix;
`row.minimum_limits` gives the smallest four per-edit output allowances that
fit the entire confirmed reference history, including edits beyond a predicted
refusal. Each field is the maximum for that field over individual edits.
For example, two one-byte hits in one edit and a single 17-byte hit in another
require two comparisons and 17 comparison bytes per edit. These measurements
grant no permission to raise a limit. Reconfirm any changed request.

Refusal edit and emission numbers start at one. No later edit extends that
prefix. Use `()` for an observed empty output trace and `None` for a missing
receipt, edit, trace or emission. Only trailing receipts or edits can be
omitted by shortening a tuple. Use positional placeholders for interior gaps.
Request, roster, scope and trace bounds are checked first. Missing evidence
then yields `incomplete` with no rows, skipping confirmation, generation and
emission checks. A silently dropped emission requires independent detection
by `confirm`. Invalid input or failed confirmation can raise; discard the result
on error. The helper performs no writes or selection. It models only output
limits; it cannot guarantee publication, file length or physical allocation.

### Compare recorded output and aligned file limits together

Use `compare_aligned_outputs` from `ozma_sdk.ozmapack_aligned_output` when
each layout also has measured local aligned volume history. Pass
`JointRequest(output, max_file_bytes)` with the preceding `Request` and one
inclusive absolute file length ceiling (integer 0 through `2**63 - 1`). Pass
a tuple of `AlignedHistory(output, alignment, file_length, catalogs)` in
request order. Here `output` is that layout's `Receipt`. The same output
history bounds, checks and per-edit limits apply.

Record `file_length` **before** the first edit, including any unpublished
suffix. Use the actual v1 alignment (powers of two from 4 KiB to 16 MiB).
Supply `catalogs` as a tuple of `ozmapack_file_growth.CatalogPoint` values:
the starting publication followed by every successful reference publication.
Each point carries its unsigned 64-bit serial, generation head, aligned
catalog start beyond the two reserved 64 KiB slots, positive byte length and
32-byte catalog digest. File positions and lengths must fit nonnegative
signed 64-bit integers. The initial catalog must fit in the observed file.
Serials must increase by one. Each subsequent catalog must start at the next
aligned position after that edit's emitted payloads. The measured catalog end
is essential even for an edit consisting entirely of hits.

Use one bounded local edit per publication with retained blocks, no imports,
no intervening writes and no suffix changes between reference edits. Require
equivalent writer, inputs, metadata, catalog serialization and source state.
The calculation assumes all other checks and I/O succeed. A trace fingerprint
alone cannot establish equivalent logical edits across layouts. At both
`start` and `release`, `confirm(stage, request, histories)` must independently
verify the exact full batch, including both sets of limits, provenance, source
eligibility, grants, file identity, initial length, alignment, catalog points
and ordered output evidence. Return literal `True` only on success. A changed
or unconfirmed batch must not be used. Confirmation failure raises
`PermissionError`. The helper checks structural consistency; it cannot inspect
the files, verify a digest against bytes or establish exclusivity itself.

Mark missing histories, output receipts, alignment, initial length, catalog
tuples or individual points with `None`. A short tuple of histories or points
also indicates missing evidence. Use the preceding missing-output conventions.
Incomplete batches give `incomplete` with no rows or confirmation after
envelope checks. Invalid bounds or malformed envelopes raise `ValueError`.
Complete batches must be consistent through the final reference generation,
even after the first predicted refusal.

Read `rows` in request order. `completed` counts the prefix that fits;
`first_refusal` is the one-based edit, or `None` on success. `stage` and
`limit` explain the first stop:

* `admission`: the initial file exceeds the cap. Keep the suffix. Otherwise
  discard it before processing output, including at exact equality.
* `output`: the four-limit check refuses this emission before charging it.
* `extension`: a new nonempty record would exceed the file cap after aligning
  its start. Include its output charge but exclude the failed extension and
  its gap. A new empty leaf consumes a count and aligns the cursor without
  extending the file. A hit never advances the cursor.
* `catalog`: all emissions fit but the measured catalog end exceeds the cap.
  The check occurs after the local SQLite commit and before copying the
  catalog into the volume. Reopen after an actual publication failure.
* `complete`: all edits fit. No refusal, emission or limit is reported.

`emission` is one-based only for `output` and `extension`. `charged` uses the
four `Limits` fields for accepted expenditure on the stopping edit (last edit
on success). `published_end` is the last published EOF; `file_length` includes
any remaining `suffix` bytes. For example, with 4 KiB alignment and a clean
published EOF of 180,224, a new three-byte leaf needs an end of 180,227.
At cap 180,226 a zero new-block allowance fails at `output`; with one block
and three bytes available it fails at `extension` with three bytes charged
and zero suffix. At cap 180,227 the leaf fits but a following catalog cannot,
leaving a three-byte suffix.

`row.minimum_file_bytes` is the smallest file ceiling that accommodates the
entire measured reference history, assuming sufficient output allowances.
It includes admission of any initial unpublished suffix. The catalog ends
increase with every publication, so the peak is the larger of the initial
file length and the final catalog end. `row.peak_edit` identifies where that
length was first needed: zero for admission (including a tie), otherwise the
one-based final edit. These fields describe the full reference even when
the proposed limits stop earlier. Use `first_refusal` and `stage` to locate
that earlier stop. The peak excludes temporary files and physical allocation.

`completing_layouts` lists the layouts that finish in request order. An empty
tuple can mean missing evidence or no feasible layout; check `outcome`.
The overall outcome is `complete` if any layout finishes, `infeasible` if
none does. `authority` is always `none`. This comparison does not choose a
layout, write data, reserve space, authorize a retry or predict allocation.

### Cap an aligned workspace's file length

Use `pack.workspace(expected=head, max_file_bytes=limit)` on an existing
writable aligned package. The inclusive limit is an absolute file length in
bytes, shared by every edit and the final publication. It must be an integer
from 0 through `2**63 - 1`. Omit it or use `None` for ordinary behavior.
Compact SQLite packages and physical imports (`reflink=True`) do not support
this limit and raise `ValueError` when it is supplied.

Under the writer lock, a file already over the limit is refused before any
unpublished suffix is truncated. Otherwise the usual suffix cleanup runs.
Each extending block write must fit, including its alignment gap. At workspace
exit the entire aligned catalog must also fit, even if every block was reused.
The writer raises `ValueError('file byte limit')` before the write or catalog
copy that would cross the limit. Let it escape the workspace. Earlier writes
can leave an unpublished suffix within the limit; the previous generation
remains readable. A catalog refusal invalidates the writable handle after the
temporary database has committed. Reopen and check the head before retrying.

Keep exclusive control of the package file. The limit applies to its logical
length (`st_size`), including the existing headers. It excludes temporary
files, physical allocation and other writers outside the SDK's locking protocol.

`checked_append`, `checked_append_grouped_large` and `checked_batch_relayout`
accept the same `max_file_bytes` keyword for the workspace they open. For
batch conversion the limit covers the entire batch, independently of the
estimated `max_new_bytes`. A conversion that reuses existing blocks can still
require space for a new catalog. An entirely unchanged batch validates the
limit and storage type but opens no workspace and makes no file-length check.

### Cap an aligned snapshot

Use `pack.snapshot(destination, alignment=4096, max_file_bytes=limit)` to
bound the new aligned file from header reservation through catalog publication.
An aligned source can omit `alignment` to keep its current alignment. A compact
source needs an explicit alignment. The same integer range applies as for a
workspace. Compact output and `reflink=True` reject a supplied limit.

The cap applies to the staged volume and the published file. It excludes the
source file, separate SQLite scratch files and physical allocation. A repack
keeps committed history but omits superseded catalogs and unpublished suffixes,
so source length alone cannot tell you whether the snapshot will fit. A limit
refusal leaves the destination absent or preserves its previous contents.

### Append with a fresh layout check

For a single edit on an idle writable local handle, use the independently
trusted package ID and current `Pin` from the example above:

```python
from ozma_sdk.ozmapack_layout import checked_append

updated = checked_append(pack, package_id, pin, b'next', layout='paged',
                         evidence={'operation': 'extend'})
```

The helper runs `check_layout` anew with the same `max_nodes` and `max_edges`
options, then owns one workspace and returns the new `Pin` after successful
publication. Pass `stream`, `paged` or `grouped` explicitly. Any can start an empty
binding. The append accepts 1 byte through 8 MiB of immutable bytes; check
limits apply to the input tree. A mismatched shape or exceeded traversal
limit fails before workspace entry. No earlier layout report is accepted.

The trusted pin selects both resource and representation. The workspace
checks its generation under the write lock and the writer checks the revision
again. A concurrent commit can invalidate preflight even if the resource
itself did not change. Reopen stale handles and reassess the desired pin.
Use the handle exclusively. Calling inside another workspace is rejected;
the helper cannot join a larger atomic batch. For `grouped`, checked append
scans the input geometry once before locking. Under the lock it checks the
local catalog for changes and resolves the same package, binding, revision,
kind, root, length and height before rebuilding the right edge. Even an
intervening database write that leaves the head unchanged can cause refusal.
Ordinary grouped append still scans inside its workspace. Geometry alone does not verify
retained bytes, establish writer provenance or grant permission to edit.

### Opt in to larger traversal budgets

For a trusted, stable local catalog, use `check_layout_strict(pack, package_id,
pin, max_nodes=32768, max_edges=262144)` from `ozma_sdk.ozmapack_layout`
to limit the child slots decoded even when inspection fails. Both limits
are required and may be lowered to zero. Before decoding a branch as JSON,
the inspector checks its byte framing against the remaining slot allowance.
Raw reads, hashing and byte scanning can still occur. The check does not
verify leaf contents or transfer its allowance to a subsequent edit.

For trusted local catalogs, `check_layout_large` inspects the same shapes
with larger explicit budgets. `checked_append_grouped_large` selects only
`grouped` (including first growth of an empty binding). It repeats the full
preflight on each call and has the same locking, pin, evidence and payload
rules as `checked_append`. No inspection report can be supplied to an edit.

```python
from ozma_sdk.ozmapack_layout import checked_append_grouped_large

updated = checked_append_grouped_large(pack, package_id, pin, b'next',
                                       max_nodes=12000, max_edges=80000)
```

Both functions require two integer limits: `0 <= max_nodes <= 32768`
and `0 <= max_edges <= 262144`. Count distinct digests including referenced
leaves, and child slots across distinct branches. The walker retains one
shape per visited digest and branch lists along the active path (v1 height
at most 16). More sharing can reduce node counts while consuming many slots.
Choose limits for the available memory and work budget. The limits apply to
the input; a successful edit may exceed the next call's budget. For continued
growth plan segmentation or bounded conversion before reaching the hard caps.
Ordinary grouped append, `check_layout`, `checked_append` and other consumers
keep their original limits. These options do not extend inventory budgets.

### Inventory larger pinned trees

For an already trusted, stable local package, enumerate stored blocks of
committed bindings with three explicit budgets:

```python
from ozma_sdk.ozmapack_dependencies import dependencies_large

inventory = dependencies_large(pack, package_id, [pin], max_blocks=12000,
                               max_edges=80000, max_memberships=12000)
```

Supply 1–128 pins, including historical generations if needed. Nonnegative
integer limits may be at most 32768 distinct blocks, 262144 child slots
across distinct branches and 262144 (pin index, block) memberships. A
repeated child keeps every ordered slot but contributes only one membership
per pin. Duplicate requests retain separate indexes. The returned `Inventory`
is complete for those pins or the call raises. Choose limits for the union
of the selected trees and the number of references to shared blocks.

Unlike layout inspection, inventory reads and validates each distinct leaf
payload. It does not check canonical layout, full history or authorization.
No provider or active transaction is accepted. Existing `dependencies`,
plan coverage, cache projection and plan scrub keep their own limits and
do not consume this result as a substitute for their inventory checks.

### Compare a larger selection with leaf plans

For an authorized selection in a trusted stable local package, submit every
pin and every ordered `(digest, LeafPlan)` declaration in the same call:

```python
from ozma_sdk.ozmapack_plan_coverage import plan_coverage_large

coverage = plan_coverage_large(pack, package_id, pins, entries, scope='archive',
                               max_blocks=12000, max_edges=80000, max_memberships=48000)
```

All three `dependencies_large` budgets are mandatory. One inventory covers
the entire selection. The original plan limits still apply: 8192 declarations
including duplicates, 32 piece slots per plan, 65536 locations and 4294967296
declared piece bytes. Repeated digests require identical plans. Different
digests cannot reuse a location or coding group ID. Splitting the selection
can hide these conflicts. Invalid plans or exhausted limits raise.

The returned `PlanCoverage` preserves pin references and declaration indexes.
An empty declaration list reports every leaf missing. `exact` requires no
missing, extra or length-mismatched declarations. It says nothing about
branch protection, authorization or actual availability. Ordinary coverage,
plan scrub and cache projection retain their existing inventory limits.

### Scrub a larger exact plan selection

`ozma_sdk.ozmapack_plan_scrub.scrub_plans_large` takes the same source,
target, stage and grant callbacks as `scrub_plans`. Supply all five budgets:
`max_blocks`, `max_edges`, `max_memberships` for `plan_coverage_large`,
and `max_reads`, `max_bytes` for external attempts. Existing plan and stage
caps apply. Submit the whole selection together. Authorize local inventory
separately: it reads local payloads even with zero external budget. Coverage
must be exact before any source or target callbacks run.

External budgets may range from zero through 73728 reads and 73728 × 65536
bytes respectively. Attempted reads including misses consume their requested
sizes. Supply independent originals and freshly observe each target's leaf
digest, location, stage ID and bytes together. Live grants are checked around
reads. Denial raises. Stale identities, missing stages, unavailable data,
mismatches or exhausted budgets cannot yield `all_matched`. Inspect
`limit_hit`, `unchecked` and `unconfirmed`; `partial` alone cannot establish
success. This is read-only evidence at observation time for supplied leaf
plans only. It grants no repair authority. `scrub_plans` keeps its original
inventory limits.

### Bind an uncached thin read to expected write attempts

Use `ozma_sdk.ozmapack_attempt_reader.attempt_leaf_reader` as the `blocks`
provider when a digest match alone is insufficient. `select(key)` returns
`(plan, attempts)` for that digest. Supply one `(location, stage_id)` pair
per declared location, with distinct locations and distinct stage IDs.
Use a trusted selection and never reuse attempt IDs. Keep grants valid
throughout. `authorize(key)` and `authorize_target(key, location, stage_id)`
must return literal `True`. `readback(location, size)` must return a fresh
`PieceReadback` containing identity and bytes from the same observation.

Set `max_fetches` (1–32) and `max_bytes` (0–2,097,152) per leaf invocation.
Stale identities and authorized misses (`Unavailable`) consume budget and
allow another replica or same-group XOR reconstruction. Denial and transport
errors abort the read. A range can require several leaf invocations. Cache
hits bypass this provider, so use an uncached handle for fresh attempt checks.
A digest cached through a historical pin can serve a current binding even
after the expected attempt changes. Reflect access revocation in the live
cache grant too: changing only the provider grant cannot deny a warm hit.
Explicit eviction affects only the handle on which it is requested.
Successful reads do not verify unused targets; scrub those separately.

### Bound provider work for one uncached range

`ozma_sdk.ozmapack_attempt_range.read_attempt_range` takes an open package,
expected package ID, retained `Pin`, byte offset and length. Use a stable,
read-only compact thin catalog with local branches, external leaves and no
installed provider or cache. Authorize the catalog and selection separately.
Supply the `attempt_leaf_reader` callbacks and per-leaf limits above, plus
`max_total_fetches` (0–65,536) and `max_total_bytes` (0–128 MiB). The ordinary
8 MiB range limit still applies.

Each readback consumes one attempt and the full requested piece length,
including repeated digests, misses and short replies. Exhaustion raises
before the next provider request. The reader rechecks grants before returning
`data`, `leaf_visits`, `attempts` and `requested_bytes`. Failure returns no
partial result. Bound callback-internal work and retries separately. A new
range call starts a new budget.

### Compare measured layout and cache schedules

`ozma_sdk.ozmapack_schedule_comparison.compare_schedule_prefixes` compares
1–32 ordered schedules for the same workload, starting retention, alignment
(4096 or 65536) and 1–32 ordered phases. Use append-only histories without
repacking, truncation or decreasing protection payload. Supply lowercase
SHA-256 fingerprints for the workload, schedules, phases, checkpoints and
trials. Include phase position in its identity, even for repeated demands.

For each phase measure the identical demand uncached (`-1`), on a fresh
cache (`0`), then on that cache for the requested 0–8 warm passes. Count
one provider call per uncached nonempty leaf visit (1–65536 bytes). Each
hit saves exactly one such call. Piece attempts and retries use different
counters. Supply byte costs for local conversion reads and added payload.
All counters and totals are nonnegative integers below 2⁶³.

`confirm(request, receipt)` must independently verify the exact measurements,
trial continuity, checkpoint history and current grants. Fingerprints alone
provide no such evidence. Return literal `True` for each receipt before
comparison and again before releasing results, including excluded rows.
Missing or failed measurements yield `incomplete` without rankings.

Inclusive `max_file` and `max_retained` ceilings apply before comparison.
If no row qualifies the result is `infeasible`. The frontier minimizes
provider calls and bytes (fill once plus measured warm passes), conversion
reads, added conversion and edit bytes separately, final protection bytes
and retained payload. Cold controls are reported separately. Equal frontier
costs remain tied. Results authorize no changes or future projections.

### Compare measured cache policy changes

`ozma_sdk.ozmapack_switch_comparison.compare_switches(request, receipts,
confirm=confirm)` compares 1–128 distinct policy schedules over the same
1–128 ordered phases. Include repeats explicitly. Use one historical
selection, protection plan and grant epoch. Supply a cold `(calls, bytes)`
pair per phase for positive protected leaf reads. Use lowercase 64-digit hex
fingerprints for demand, selection, epoch, policies, trials and handles.

Supply one receipt per schedule in order. Each `Run` covers a maximal
interval `[start, stop)` of unchanged policy. Pair its uncached control
(`Pass` index −1) with a complete pass starting empty (index 0). Preserve
the same cached handle throughout that interval. A change starts a fresh
handle and charges the entire refill, even when returning to an earlier
policy. Across alternatives the same trial or handle fingerprint may only
refer to an identical run. Charge it in full to each alternative.

Set independent inclusive `Costs` ceilings for provider calls and bytes,
piece calls and bytes, local projection bytes and cached handles. Charge
both start and release projections per run. The cold control is a reference;
its traffic and handle are excluded from the schedule costs. The result
lists all exclusions, nondominated alternatives and exact ties. If all
complete schedules exceed limits the outcome is `infeasible`.

`confirm(stage, request, receipts)` must independently confirm the immutable
batch at `start` and `release`, including actual admission decisions, handle
continuity, freshness, historical owners and uninterrupted authorization.
Counters alone cannot establish these facts. Missing, contradictory or
unconfirmed evidence raises without a partial result. The comparison grants
no authority and performs no policy change.

### Compare cache schedules across physical selections

`ozma_sdk.ozmapack_selection_switch_comparison.compare_selections` accepts a
`Manifest` and ordered `Evidence` batches for 2–16 physical selections.
Declare the same 1–128 permitted schedules for every selection, each with
the same number of explicit phases (1–128). `confirm_scope` must independently
verify the complete candidate list and equivalent logical demand, historical
ownership, protection obligations, grant context and epoch at start and
release. `confirm_schedule` checks each selection's own switch evidence.
Trial and handle identities cannot be reassigned across selections.

In addition to the six cache costs, supply inclusive limits for retained
raw payload, staged locations and bytes, and protected union locations and
bytes. The raw payload must match one local projection. Empty replicas can
occupy staging slots even when no payload is staged. Confirm exact inventory
membership and attempts separately; totals cannot establish either.

With `same_policy=True`, compare alternatives only within each identical
policy sequence. Otherwise all permitted sequences compete. Missing batches
or receipts yield `incomplete` without rankings. A complete matrix with no
eligible rows yields `infeasible` with exclusions. The result preserves
ties and cannot authorize conversion, placement or a policy change.

### Check cache permission alongside placement eligibility

For a stable read-only compact package with single-leaf resources, use
`ozma_sdk.ozmapack_domain_eligibility.compare_scoped(pack, gate, submissions,
cache, confirm=..., confirm_schedule=...)`. Supply `CacheScope(scope,
partitions, declarations)` with a scope from `gate.scopes`, a tuple of
partition names and one `ozmapack_cache_projection.Declaration` per owner
in exact gate order. Include historical owners even when they make no reads.
The same limits as `compare_eligible` apply, including at most 16 owners.

At start and release, `confirm(stage, gate, submissions, cache)` must return
literal `True` for the independently approved complete roster, current storage
incarnations, measurements and matching permission scope. An omitted owner
cannot be inferred from two matching partial lists. Keep the existing
schedule confirmation and independently check that measured policies used
the intended claims. This helper does not replay or inspect live handles.

Inspect `result.eligibility` for survival gaps and cost rankings and
`result.cache` for per-leaf retention claims. A historical denial prevents
retention of a shared leaf. Cache observations cannot replace durable copies.
An unproven or over-budget placement can still have a cache projection;
incomplete placement evidence withholds it. Neither result grants authority.

### Reproduce a reversion and a historical permission change

Run these two storage tests from the repository root:

```sh
PYTHONPATH=python:conformance/suites/python python3 -m unittest \
  test_ozmapack_aligned_output.AlignedOutputs.test_sparse_write_widget_revert_and_measured_catalogs \
  test_ozmapack_domain_eligibility.Eligibility.test_historical_depth_and_ram_permission_cross_product
```

The aligned test leaves 70,000 synthetic media bytes unchanged and edits
`{"v":0}` to `{"v":1}` and back. At both 4 KiB and 64 KiB alignment, the
reversion reuses one Stream record, three Grouped records or two Paged
records. Even with zero new blocks the catalog must be published. For each
layout, the measured final length admits the reversion; one byte less
leaves the preceding generation readable. The test measures lengths afresh.
Use `completing_layouts` to see which histories fit the same ceiling.

The separate compact test has two owners of the same three-byte leaf.
Two replicas of the first candidate share a bus. Increasing the historical
owner's required loss depth from one to two excludes that candidate: losing
the bus and the remaining replica's domain removes all copies. At either
depth, switching only the historical RAM permission to `deny` removes the
cache partition claim and leaves placement eligibility unchanged.

### Measure live passes for a schedule phase

Use `ozma_sdk.ozmapack_schedule_live.measure_schedule_passes(path, plan,
confirm=..., authorize=..., fetch=..., admit=...)` with a `RangeTrial`.
Supply a trusted, standalone thin SQLite catalog (at most 32 MiB, local
branches and external leaves), its file SHA-256, package ID, head and trial
fingerprint. `confirm(resolved_path, plan)` must return literal `True` before
and after replay, binding the ordered demands, grants, provider and cache
policy. Keep the file and permissions stable. Bound callback work and avoid
re-entry. The caller remains responsible for validating the source history.

Use 1–128 `(Pin, offset, length)` demands, fully in bounds and at most 8 MiB
each. Empty reads require no leaf access. The uncached control, fresh fill
and 0–8 warm passes together may cover 128 MiB of logical reads and 65,536
node visits. `max_accesses` and `max_leaf_bytes` include hits and repeated
whole leaves, up to 65,536 accesses and 128 MiB. `cache_bytes` sets a total
quota of up to 32 MiB, shared by default.

For fixed quotas supply both `RangeTrial.partitions`, a tuple of 1–64
distinct `(name, bytes)` pairs, and `claims`, a tuple of up to 65,536
`(leaf_digest, name_or_None)` references. Preserve repeated claims. Bind
the full policy and reference list into the trial fingerprint and both
confirmations. A digest with absent, unknown, conflicting or `None` claims
bypasses reuse. The caller must attest completeness: the reader cannot
detect a conflicting reference omitted from the input. Quotas must fit
the total. Each partition evicts independently without borrowing capacity.

To check claims against a separately approved history, call
`ozma_sdk.ozmapack_cache_history.validate_cache_history` with a stable
read-only local compact package, its trusted thin export path, the trial,
ordered declarations, scopes, selected scope and explicit block, edge,
membership and claim limits. `confirm_owners` must attest the exact source,
path, trial, declarations, scopes and scope before and after validation.
Include owners outside the read ranges. The selected roots, revisions,
demand pins and ordered claims must agree, including duplicate claims.
The returned projection grants no access and cannot reveal owners omitted
from both the declarations and the independent approval.

`ozma_sdk.ozmapack_cache_history.measure_guarded_passes` combines these
checks for one partitioned trial. It validates the selected history twice,
with the projection limits applying separately to each validation, and
checks that the local source stays unchanged across the trial. Supply
`confirm_epoch(stage, epoch, pack, path, plan, declarations, scopes, scope)`
alongside `confirm_owners` and the live read callbacks. Require the same
caller-managed authorization version at `start` and `release`. Return literal
`True` only for a fresh approved trial whose owners and grants remained
valid, including after the final leaf check. The checks are sequential;
the caller tracks revocations and prevents reuse of consumed trial IDs.

To bound the local cost of checking owners, use `measure_budgeted_guarded_passes`
from the same module. Set `max_projection_bytes` to an inclusive allowance
from zero through 4 GiB shared by both checks. Each check charges the stored
payload of each distinct compact block once. A shared block visited in both
checks is charged twice. `BudgetedPasses.start` and `.release` report leaf
and branch counts and bytes separately; `.passes` contains the live results.
The allowance excludes SQLite metadata, physical I/O, thin catalog checks
and provider traffic. Exhaustion during the second check can follow provider
reads. It withholds all results and skips release approval.

For a larger history, `project_cache_claims_many`, `exact_plan_coverage_many`
and `measure_budgeted_guarded_passes_many` accept an explicit `max_owners`
from 1 through 1,152. The last also requires a separate `max_demands` in
the same range. For example, nine generations of 128 tiles can require
1,152 owner declarations even for one requested range. Include every
independently approved owner in one selection: an unread historical owner
can still prohibit retaining a shared leaf. Splitting the selection can
lose that restriction. Existing entry points retain their 128 limits.
The larger counts grant no extra claims, memberships, leaf accesses,
projection bytes or provider traffic.

`authorize(pin, key)` must confirm live access and origin availability even
on hits. `fetch(key)` supplies complete leaf bytes. `admit(pin, key, size)`
controls reuse. Only literal `True` grants access or admission. The helper
returns the complete tuple of `Pass` records or raises without returning a
prefix. Keep verification, piece attempts and unrelated reads outside these
measurements. Confirm the resulting phase independently during comparison.

### Measure an ordered trace of uncached ranges

`ozma_sdk.ozmapack_range_trace.measure_range_trace` takes a bare thin package,
expected package ID and 1–128 `(Pin, offset, length)` demands. Supply the
catalog tip as `expected_head`. Historical pins are allowed. Each range must
be positive, fully in bounds and at most 8 MiB; the trace may request up to
128 MiB of logical content. All demands are validated before provider reads.
The four callbacks from `read_attempt_range` take the demand's pin as an
additional first argument. Keep grants stable through the final recheck.

Set `max_fetches` and `max_bytes` per leaf, `max_range_fetches` and
`max_range_bytes` per range, and `max_trace_fetches` and `max_trace_bytes`
for all provider attempts together. Both range and trace budgets allow up
to 65,536 calls and 128 MiB each. The trace stops at the first refusal:

* `complete`: every range verified.
* `failed`: an observed range exhausted its own limits or available pieces.
* `incomplete`: the trace allowance prevented a further provider request.

`samples` includes the stopped demand and its actual costs. `unobserved`
counts later demands. `unavailable` counts only explicit provider absence,
while `requested_bytes` includes missing, stale and corrupt responses.
Denial, catalog drift and transport errors propagate. No result contains
payload bytes, ranks alternatives or authorizes retries.

### Check larger sets of protection declarations

`ozma_sdk.ozmapack_plan_coverage.exact_plan_coverage_large` checks all leaf
declarations for the selected pins in one collision scope. Specify all six
limits: `max_entries` (32,768 including repeats), `max_locations` (65,536),
`max_piece_bytes` (4 GiB), `max_blocks` (32,768 including branches),
`max_edges` and `max_memberships` (262,144 each). Missing, extra, conflicting
or wrong-length declarations raise. This checks declarations only. Existing
coverage, staging, accounting and `scrub_plans_large` retain their 8,192-entry limits.

For 8,193–32,768 raw declarations, use
`ozma_sdk.ozmapack_plan_scrub.scrub_exact_plans_large` with the six limits
above plus `max_reads` and `max_bytes`. Supply the same independent original
reader, live grants, expected stages and fresh target readback as `scrub_plans`.
The 73,728-read maximum includes both originals and targets. For example,
8,193 distinct leaves and 65,536 targets need 73,729 reads for full success.
That selection exceeds the limit of `scrub_exact_plans_large` by one read.
Check `all_matched` before treating every target as confirmed at read time.

For the same large selections, `scrub_plans_maximum` accepts explicit
budgets up to 97,794 reads and 6,409,027,584 requested bytes. At most 128
roots and 64 children per branch imply at least 510 branches in a full
32,768-block inventory. That leaves at most 32,258 distinct originals plus
65,536 targets. These ceilings do not cover work inside callbacks. This
entry point rechecks grants for attempted source and target reads before
returning even partial results. Keep grants stable throughout the scrub;
the rechecks do not form an atomic snapshot.

### Compare observed cutover windows

Use [retrospective cutover analysis](ozmapack-cutover.md) to distinguish
per-pin and synchronized coverage across an observed series of old and new
attempts. The caller must supply the full evidence grid, including explicit
unknowns. A successful read alone cannot establish sustained eligibility.

### Include changes of expected write attempt in staging estimates

For larger plan comparisons, `ozma_sdk.ozmapack_history_plan_delta.history_plan_delta_maximum`
accepts up to 32,768 declarations on each side. Set independent entry,
location and encoded-byte limits for the baseline and retained union, plus
shared block, edge and membership limits. `max_staged_locations` and
`max_staged_bytes` bound all fresh pieces before subtracting any removals.
Moving an empty piece consumes one location and zero bytes. This comparison
tracks piece identities only; attempt changes require separate accounting.

Use `ozma_sdk.ozmapack_attempt_staging.estimate_attempt_staging_maximum`
with the same eleven limits and complete `baseline_attempts` and
`union_attempts` to include changed attempt IDs. The two staging limits
apply to fresh and rotated pieces together. Both sides may contain up to
32,768 raw declarations, with a separate 65,536-location limit per side.
Repeated references to a single retained location count once per rotation.

To compare this estimate with fresh observations, call
`ozma_sdk.ozmapack_staging_divergence.diagnose_staging_divergence` on a
stable local catalog with an expected package and head. Supply the same
ordered baseline and current pins, declarations and attempt pairs to this
single call. It walks the inventory twice with the same per-walk limits.
The actual number of union declarations determines which recovery limits
apply: standard for 1–8,192 and maximum for 8,193–32,768. Repeated rows
count toward this total. Supply each required declaration without padding.
Only the recovery pass uses the external read and byte budgets. Keep grants
valid throughout. Incomplete observation or detected catalog drift raises
without returning a partial diagnostic.

For an aligned package, the diagnostic checks the open handle's initial
serial against the handle and latest header at each checkpoint, including
between passes and before return. A same-head serial advance invalidates
the observation. This check follows the open file. A pathname can be
replaced while that file remains open, and a repack can reuse a serial.
If a specific publication is required, independently verify the trusted
file identity and expected serial before the call. Keep the pathname
binding stable if it matters. The diagnostic grants no namespace authority.

`predicted_unconfirmed` and `predicted_matched` divide the fresh and rotated
targets by observed outcome. `unexpected_unconfirmed` lists failures among
unchanged retained targets. Inspect locations even when the outstanding byte
count is zero: an empty replica can still be missing. A match cannot establish
when a write occurred. The diagnostic neither joins saved reports nor grants
permission to repair, overwrite or retire a target.

`ozma_sdk.ozmapack_attempt_staging.estimate_attempt_staging` takes the
`history_plan_delta` inputs plus `baseline_attempts`, `union_attempts` and
`max_staged_locations`. Supply a list or tuple of `(location, attempt)`
tuples for every target on each side, including baseline targets being
dropped. Each attempt ID must identify one location across the transition.

`staged_locations` and `staged_bytes` include the plan delta's fresh pieces
and each retained piece whose expected attempt changed. `rotated` lists
those retained locations. Empty pieces consume a location even at zero
bytes. Both staging limits are inclusive. Dropping a declaration gives no
credit. These are declared costs on a trusted stable catalog. Even a zero
estimate requires fresh observations to establish target health.

### Account for outstanding protection after interruption

For 8,193–32,768 raw declarations use `account_recovery_maximum` from
`ozma_sdk.ozmapack_recovery_accounting`. Supply the same expected head,
attempt bindings and callbacks as `account_recovery`, plus all eight
explicit budgets of `scrub_plans_maximum`. One fresh scrub charges both
original and target reads. Only target pieces contribute to the reported
payload. Incomplete observations withhold target rows, counts and totals.
Keep grants stable through the final checks; these observations confer no
permission to replace or retire pieces.

Call `ozma_sdk.ozmapack_recovery_accounting.account_recovery` with a stable
local package, expected package ID, retained pins and complete plan entries.
Supply `expected_head`, `scope`, the five scrub budgets and the same callbacks
as `scrub_plans_large`. Instead of a stage map, pass `attempts` as a list or
tuple of `(location, expected_stage)` pairs, including unwritten pieces.
Duplicate locations or stage IDs are rejected. Use independent originals and
uncached target reads. Raise `Unavailable` only for authorized absence;
propagate transport errors. Keep grants valid throughout the observation.

`complete` means every target was checked. `all_matched` requires a complete,
nonempty observation in which every target matched at its read time.
On complete reports, `unconfirmed_count` counts distinct target locations
with `target_unavailable`, `wrong_identity` or `mismatch` outcomes. This
includes zero-length copies and XOR slots. A missing empty copy contributes
one unconfirmed target and zero outstanding bytes. A plan with no targets
is invalid.

`outstanding_bytes` is the sum of `missing_bytes` and `conflicting_bytes`.
For example, a missing 4 KiB copy and a stale 32 KiB parity attempt leave
36 KiB outstanding.
Each target records the expected piece, location, stage and observed outcome.
Byte totals include encoding padding. Incomplete results have `all_matched`
false, no target rows, and `None` for `unconfirmed_count` and byte totals.
Revocation raises `PermissionError`. The observations grant
no authority to retry, replace or retire a piece. Repeat the scrub after any
change; external stores can change between reads.

### Estimate additional retained block bytes

On a stable trusted local catalog, supply an explicit committed plain-byte
pin and one target layout. The estimate reads the complete source and uses
the writer's canonical packing without opening a workspace or storing blocks.

```python
from ozma_sdk.ozmapack_relayout_estimate import estimate_relayout

cost = estimate_relayout(pack, package_id, pin, layout='grouped',
                         max_bytes=8388608, max_blocks=4096, max_operations=32768)
```

`output_bytes` sums each distinct target leaf and serialized branch once.
`new_bytes` counts only digests absent from the local store at `catalog_head`,
including reuse from other bindings and history. For a historical source the
reuse set is still today's open catalog. `unchanged` compares tree identity
with the source: a different tree may also cost zero new bytes. Empty inputs
are refused. The estimate excludes metadata, physical alignment, journals,
catalog publication and time. It gives no write authority or reservation.

All limits are required nonnegative integers: at most 128 MiB logical input,
32768 distinct output blocks and 262144 operations. Each source block fetch,
output emission (including repeats) and distinct target lookup costs one
operation. Exhaustion raises without a partial report. Keep the handle idle
and exclusive. Reassess on catalog changes and use current generation and
revision preconditions for any later explicit conversion.

### Compare explicit relayout targets

Use a trusted catalog head separately from the source pin, which can be
historical. On an idle, stable local handle:

```python
from ozma_sdk.ozmapack_layout_comparison import compare_layouts

report = compare_layouts(pack, package_id, pin, expected_head=trusted_head,
                         layouts=('stream', 'grouped', 'paged'),
                         max_bytes=24*1024**2, max_blocks=8192, max_operations=65536)
```

Supply a nonempty list or tuple of distinct layout names. The source root,
height and size identify the pinned tree. `options` retains caller order;
each entry contains `estimate`, `reused_blocks` and `reused_bytes`. Only
requested targets are built. A target can reuse every block while changing
the source tree. Each estimate uses the same catalog, including retained
history. No hypothetical output is added to another candidate's reuse set.

The three mandatory nonnegative integer budgets cover the entire call:
128 MiB logical input at most (source size once per target), 32768 distinct
output blocks summed per target and 262144 estimator operations. Charge a
shared output digest once for each target that emits it. Operations count
source block reads, emissions and distinct lookups. Even unchanged targets
consume budget. A stale head, detected catalog change or failed estimate
raises without a partial report. No ranking, allocation prediction, edit
authorization or automatic layout change is implied.

### Estimate the aligned block region

For a sole relayout of a current-head binding on an idle, stable, local
aligned volume, use the same explicit budgets as `estimate_relayout`:

```python
from ozma_sdk.ozmapack_relayout_estimate import estimate_aligned_relayout

region = estimate_aligned_relayout(pack, package_id, pin, layout='paged',
                                   max_bytes=8388608, max_blocks=4096, max_operations=32768)
```

`committed_end` is the published volume end, even if an interrupted edit
left trailing bytes. `block_end` is the exclusive end after adding
`estimate.new_bytes` and `block_gaps` (including any gap before the first
new block). Each new digest is placed once in writer order. Reused blocks
do not advance the cursor. `catalog_padding` then leads to `catalog_start`.
If `estimate.unchanged` is true the writer would refuse; `catalog_start` is
`None` and padding is zero. A changed tree with all blocks reused still
needs a new catalog. Catalog length, final file length and physical allocation
are unknown. No publication or reservation occurs. Reassess after any
catalog change. Use the ordinary payload estimator for historical pins.

### Evaluate caller-measured layout alternatives

`ozma_sdk.ozmapack_layout_advice.advise_layout` is optional and read-only.
On a trusted, stable, idle local package, supply the current committed `Pin`,
its independently trusted catalog head and an explicit set of candidates
including the current canonical tree. For each candidate supply one
`TraceMeasurement(package_id, catalog_head, pin, layout, target_root, trace,
volume, scan_calls, edit_bytes)`. Bind `target_root` to the compared tree
**before** the measured edits. For aligned files `volume` is the source
`(alignment, serial, committed_end)` tuple; use `None` for compact files.
`trace` is a lowercase 64-hex digest of a caller-defined workload and
measurement protocol. Use the same trace for every candidate. Count calls
for the declared scan and incremental raw retained block bytes from edits
alone, excluding conversion. Use `None` for missing observations.

```python
from ozma_sdk.ozmapack_layout_advice import advise_layout

result = advise_layout(pack, package_id, pin, expected_head=trusted_head,
    layouts=targets, measurements=observations, trace=trace_digest,
    objective='retained_bytes', max_scan_calls=scan_limit,
    max_conversion_bytes=input_limit, max_new_bytes=payload_limit,
    max_gap_bytes=gap_limit, max_bytes=input_budget,
    max_blocks=block_budget, max_operations=operation_budget)
```

Choose one minimum: `scan_calls`, `edit_bytes`, or `retained_bytes` (new
conversion payload plus edit bytes). All ceilings are inclusive. Keeping
the same tree costs zero conversion input; a changed tree consumes the full
logical size even with complete reuse. Set `max_gap_bytes=None` explicitly
to omit gap checking. Otherwise the source must be aligned; fresh aligned
estimates count block gaps plus catalog padding, excluding catalog length
and future edits. Budget for both the comparison and these extra estimates
under the original aggregate caps. The helper never uses supplied estimates.

`keep` and `alternative` identify a unique minimum. `tied` reports all equal
minima without selecting one. `infeasible` means every candidate violated a
ceiling. `insufficient_evidence` covers missing observations, unavailable
gap evidence and exhausted evaluation budgets. Invalid or stale inputs raise.
No outcome grants authority or changes data. The SDK checks identity and
recomputes conversion costs; it cannot authenticate measurements, verify
that a trace was run as declared or predict future demand.

### Require a minimum improvement before a discretionary switch

Optionally pass `minimum_savings` to `advise_layout`. Omit it or pass `None`
for the original behavior. An explicit value must be an integer from zero
through `2**63 - 1`, excluding booleans. Use scan calls for `scan_calls`,
edit payload bytes for `edit_bytes`, or conversion plus edit payload bytes
for `retained_bytes`. Choose the floor for the declared trace and objective.

Feasibility and tied minima are resolved first. For a feasible current layout
and a unique better alternative, compare the current objective value minus
the alternative's value with the floor. Equality passes (`minimum savings met`).
A smaller gain returns `keep` with reason `below minimum savings`. If the
current layout violates a ceiling and a unique feasible winner exists, the
floor cannot retain the excluded layout: the result is `alternative` with
reason `current layout infeasible`. Scores and exclusions remain available.
Missing evidence, infeasibility and ties never select a fallback. The floor
does not predict future savings, authorize edits or perform a conversion.

### Compare measured layout and cache combinations

Use `ozma_sdk.ozmapack_joint_comparison` for a caller-controlled trial with
positive range reads, a cold cache and external leaf retrieval through the
bounded piece reader. First call `measure_layouts` with a `Source` naming
the package, current head, current pin and source root. Supply `layouts`,
`max_bytes`, `max_blocks` and `max_operations` as for `compare_layouts`.
Keep the returned snapshot intact. It can be reused offline for comparisons
of that same catalog state; repeat measurement after a catalog change.

Declare a common `Workload` with the trace and permission digests, cache
capacity, request count and logical bytes. For each of 1–128 expected `Pair`
values, bind the layout and conversion root to the post-edit read root and
digests of the cache configuration and protection plan. Use the same edits
and retention rules across candidates. Identify the counting protocol,
admission rules, reference restrictions, quotas and available routes in the
corresponding caller manifests. Supply one `Observation` per pair.

```python
from ozma_sdk.ozmapack_joint_comparison import compare_pairs

result = compare_pairs(snapshot, workload, candidates=pairs, observations=trials,
                       objective='piece_bytes', ceilings=limits)
```

Each field of `Costs` requires an inclusive nonnegative integer ceiling below
2**63. Choose any one field to minimize. `scan_calls` counts provider calls
during scans. `piece_bytes` counts returned piece bytes, including padding;
`requested_piece_bytes` also charges unavailable attempts. Count only trials
where every fetch returned the requested length or raised `Unavailable`.
Measure `peak_bytes` throughout the trial, including transient residency
within a range read. A cache hit can precede eviction in the same read.
`retained_bytes`
counts new conversion payload plus edits, excluding external protection.
`rows` lists violations and `minima` preserves all tied pairs in caller order.
Only complete evidence can yield `unique`, `tied` or `infeasible`. Missing
or incomplete trials and exhausted measurement budgets yield
`insufficient_evidence`. Inconsistent observations raise. Comparison performs
no catalog reads, validates no live grants and cannot authenticate caller
measurements. It never activates a cache or authorizes a conversion.

### Estimate an ordered batch of relayouts

On an idle, stable, trusted local package, submit 1–128 ordered `(Pin, layout)`
pairs. Every pin must be at the same explicit current head. Each resource and
representation pair may appear once. Use nonempty plain bytes only.

```python
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout

batch = estimate_batch_relayout(pack, package_id,
    [(index_pin, 'paged'), (log_pin, 'grouped')], expected_head=trusted_head,
    max_bytes=8388608, max_blocks=4096, max_operations=32768, max_new_bytes=8388608)
```

Each item preserves its standalone `estimate`. Its distinct target blocks
are partitioned into `stored` (already present, including history), `earlier`
(absent from the catalog but introduced by a preceding target), and `added`
(first charged here), with counts and raw payload bytes for each category.
The batch `new_bytes` sums `added_bytes`. Reordering changes attribution but
not the union. `unchanged` targets consume estimation budgets; skip them
when writing. A changed tree can have zero additional payload. If all targets
are unchanged, no workspace is needed.

All four nonnegative integer limits are required: 128 MiB total logical
input, 32768 distinct output digests across the union, 262144 summed
estimator operations and 128 MiB new payload maximum. Source reads, emissions
and distinct lookups are charged per target, even when targets share blocks.
Invalid input, catalog drift or exhaustion raises without partial results.
This read-only estimate neither reserves space nor predicts catalog length,
alignment padding or physical allocation. Recheck head and revisions before
any later explicit write.

### Estimate an aligned batch boundary

`estimate_aligned_batch_relayout` in `ozma_sdk.ozmapack_batch_relayout` takes
the same ordered requests and mandatory limits as `estimate_batch_relayout`.
Use only an idle, stable, local aligned volume at the requested current head.
The estimate assumes a single workspace containing just those conversions,
in order, skipping unchanged bindings. It returns the payload report in
`batch`, plus the volume serial, alignment and committed end.

`placements` lists each first new digest in writer order with its zero-based
request index, preceding gap, absolute start and payload length. Starting
from `committed_end`, `block_gaps` includes any initial alignment gap and
all gaps between new blocks. `block_end` is exclusive. `catalog_padding`
brings that offset to `catalog_start`. Reordering can move the final block
end even when the next catalog start stays the same. If every binding is
unchanged, `catalog_start` is `None`; a changed binding with all blocks
reused still has a catalog boundary. No writes, allocation estimate, catalog
length, publication guarantee or space reservation are provided.

### Commit an explicitly authorized batch

For a trusted idle writable local handle, use a current head and exact
ordered `(Pin, layout)` pairs. Supply an independent authorization callback
and the four mandatory `estimate_batch_relayout` budgets:

```python
from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout

result = checked_batch_relayout(pack, package_id, requests,
    expected_head=trusted_head, authorize=approve_selection,
    max_bytes=8388608, max_blocks=4096, max_operations=32768,
    max_new_bytes=1048576, evidence={'operation': 'relayout'})
```

`approve_selection(package_id, head, ordered_requests)` must return literal
`True` for the exact tuple before preflight and again before a changed batch
enters its workspace. Use a trusted side-effect-free callback and keep the
grant valid through the operation. The helper obtains a fresh estimate and
never accepts advice or an earlier report. It rechecks the catalog and every
binding under the write lock before staging changed items in request order.
Staged revisions must match the estimated roots, dimensions and source metadata.

`result.pins` follows request order at `result.head`, including unchanged
bindings. All unchanged returns `committed=False` without a workspace or
generation. A changed target reusing every block still commits. Pre-commit
errors abort the entire workspace. Aligned volumes can retain unreachable
bytes after rollback; publication errors after SQLite commit follow the
ordinary volume recovery rules. Reopen and reassess before any later action.
No retry, provider access, cache use or external write is attempted. Keep
exclusive use of the handle. Estimation budgets cover preflight, not the
additional writer pass or physical allocation.

The transaction covers the local catalog only. After an interruption,
reopen the package and identify the visible generation before checking
external protection. A zero-byte re-estimate and successful reads can
coexist with a missing replica or parity piece. Scrub the complete retained
selection against its intended plans and require `all_matched` to confirm
the pieces at inspection time. A rollback leaves external staging separate;
it gives no permission to discard those pieces.

### Compare caller-measured layout batches

`ozma_sdk.ozmapack_batch_comparison.compare_batches(pack, context, *,
alternatives, measurements, ceilings, max_bytes, max_blocks, max_operations,
max_new_bytes)` compares an explicit list of 1–128 distinct layout tuples.
Each tuple follows the same ordered 1–128 distinct current `Pin` bindings
in `Context(package_id, head, pins, trace, permissions, protection, cache,
capacity)`. The four context digests are caller-defined lowercase 64-hex
identities. Bind the workload, read protocol, grants, protection rules and
cache configuration consistently across all alternatives.

Supply `Measurement(context, layouts, roots, costs)` for each tuple. Roots
are in pin order after conversion and before trace edits. Fresh batch estimates
check the roots against one trusted stable local catalog. All four evaluation
limits apply cumulatively across alternatives under the batch hard caps.
`Costs(retained, cold_calls, cold_bytes, warm_calls, warm_bytes, peak)` records
raw retained block bytes including history, uncached and warm provider calls
and bytes for the same positive leaf trace, and peak cache payload bytes.
Use whole-leaf demand reads without prefetch, retries or extra traffic.
Start each alternative with a fresh cache, prime it with the same trace,
then replay the trace for warm traffic. Record `block_cache_peak_bytes()`
over both passes, including any entries evicted before a range completes.
Each avoided provider call saves at most one leaf that fit within that peak.
Use `None` for unavailable costs. Counts are caller attestations; the SDK
cannot authenticate them or establish that the declared protocol was followed.

Pass an explicit dictionary of inclusive cost ceilings, or `{}` for none.
All six axes are minimized. Every eligible row with no strictly dominating
eligible competitor is returned in caller order, including equal-cost ties.
Invalid evidence raises. Missing costs or exhausted evaluation budgets yield
`incomplete` without rows. `infeasible` retains all exclusion axes when no
row qualifies. No candidate generation, weighting, authorization or write
is performed.

### Compare explicit cache contexts

`ozma_sdk.ozmapack_cache_context_comparison.compare_cache_contexts(pack, *,
contexts, alternatives, trials, ceilings, max_bytes, max_blocks, max_operations,
max_new_bytes)` compares the same ordered batch alternatives under distinct
cache configurations. Declare 1–128 `Context` values and 1–128 layout tuples,
at most 512 combinations. Only the cache digest may vary between contexts.
The caller attests to fixed capacity, all historical references and grants,
the common trace and the measurement protocol above.

Supply one `Trial(context, measurements)` per context, with a tuple of
`Measurement` values in alternative order. Conversion roots, retained bytes
and uncached traffic must agree for each alternative across contexts. Use
the lifetime `block_cache_peak_bytes()` over fill and warm reads. Each call
to `compare_batches` consumes the remaining aggregate budgets, including
work for excluded alternatives. Invalid input raises. Missing trials or
measurements, unavailable costs and exhausted budgets yield `incomplete`
without rows. `infeasible` retains all exclusions.

For `complete`, `rows` follows context then alternative order. `frontier`
compares all eligible rows on the same six axes; `ties` groups frontier rows
with identical costs. No cache is activated, selected or authorized.

`compare_cache_contexts_once` takes the same arguments. It charges the four
traversal budgets once per distinct layout tuple across all cache settings.
Only the fresh layout estimates are shared, and only within this call.
Every configuration still requires its own measured traffic and peak. The
512-combination limit and all scope, capacity and evidence checks still apply.
The original `compare_cache_contexts` repeats estimation for each context.

### Check the history of a local workload preview

`ozma_sdk.ozmapack_preview_identity.verify_preview` checks a trusted
`PreviewManifest(context, layouts, tip, pins, roots, policy_ids)` against two
idle read-only compact local packages. The source must have exactly one
baseline generation after genesis. The preview must contain that baseline,
the ordered batch conversion and every subsequent edit generation. Only
plain byte resources are supported. Supply all bindings in context order for
each group, including unchanged bindings. For an entirely unchanged batch,
repeat the baseline group for the conversion without creating a generation.
Keep each position's root and policy digest even when its pin repeats.

Pass the source, preview and manifest positionally. Supply `context`, the
expected `batch` estimate, and `policy` (an independently obtained ordered
tuple of `(Pin, policy_digest)` pairs) by keyword. Set `max_positions` (at
most 128), the four batch estimation limits and the dependency inventory
limits `max_inventory_blocks`, `max_edges` and `max_memberships` explicitly.
The verifier recomputes the estimate and checks the generation chain,
conversion revisions and reachable dependency inventory. Success returns
`None`; stop on failure. The caller must establish the trusted scope and
policy provenance separately. Structural agreement cannot authenticate
performance measurements, reveal omitted external obligations or grant
permission to convert, publish or retire data.

### Compare protected previews

`ozma_sdk.ozmapack_verified_comparison.compare_verified` compares 1–32
explicit layout alternatives using the compact history restrictions above.
Supply a `TrustedSelection(scope, baseline, options)` with the common baseline
plans and a `TrustedOption(manifest, measurement, entries)` per alternative.
Each option includes the complete union of protection plans for its retained
history. Pass the observed baseline and scope separately, plus live read-only
`Preview(pack, measurement, policy)` values in selection order. The caller
must establish the selection, policy and measurement provenance independently.

The helper validates the baseline against the source, checks each preview,
recounts retained bytes and computes fresh plan deltas. `ceilings` applies
to the six measured costs. `max_staging` and `max_final` are inclusive ceilings
on gross staged and final external payload bytes. The eight-axis frontier
includes ties. Evaluate every alternative: a layout dominated on the first
six axes can be the only one within the protection budgets.

Set the four estimation limits, position and dependency limits above, plus
`max_entries`, `max_locations` and `max_piece_bytes` for cumulative work.
Estimation reserves half for the initial comparison and half for rechecking.
Inventory and plan budgets are split equally across one baseline pass and
two passes per option, subject to each helper's limits. Uneven work can
therefore return `incomplete` without rows even if the summed costs fit.
`infeasible` retains exclusion reasons. Invalid evidence raises. No result
authorizes execution or establishes that the declared pieces are available.

### Compare cache settings with verified protection costs

`ozma_sdk.ozmapack_verified_cache.compare_verified_cache` takes a source
and keyword arguments `contexts`, `selections` and `previews` in matching
order. Supply one `TrustedSelection` and one tuple of live `Preview` values
per cache context. Use 1–128 distinct contexts and the same 1–32 ordered
layout alternatives in each, up to 512 combinations. Only cache identity
and warm traffic and peak measurements may vary. Share the same trusted
baseline tuple across selections. For each layout reuse the same open
preview handle and union entries tuple, with matching history and policy
evidence. Supply `baseline` and `scope` independently as in `compare_verified`.

Independently authorize access before opening catalogs. For each cell,
`confirm(context, trusted_option, preview)` must return literal `True` for
the exact binding and current grants before evaluation and again before
returning complete or infeasible results, including excluded rows. Keep the
grants valid throughout. The callback cannot establish measurement provenance
on its own. No result authorizes a write or cache activation.

Use the same `ceilings`, `max_staging`, `max_final` and work arguments as
`compare_verified`. The four estimation budgets use the `compare_batches`
caps and split equally across three passes. The position budget also covers
the cache pass and retained positions for each additional context. The
remaining inventory and plan limits apply to the common protection check.
Incomplete comparisons withhold all rows. Complete comparisons preserve
every exclusion and report the eight-axis `frontier` and equal-cost `ties`.
No history or grant is reused across calls.

### Limit retained payload from edits independently of conversion

`ozma_sdk.ozmapack_verified_cache.compare_verified_cache_edits` accepts the
same matrix as `compare_verified_cache`. Add `request_sizes`, `edit_budget`
and `max_edit_bytes`. Pass one common tuple of requested byte counts, one
per committed generation after conversion. Sum the requests across resources
in each generation. Exclude the conversion itself and uncommitted attempts.
Use `()` for a history ending at conversion. The catalog cannot establish the
requested sizes. `confirm(context, option, preview, request_sizes)` must
attest the workload, sizes and live grants for every cell before and after
evaluation, including excluded alternatives.

Supply an additional `EditBudget(steps, requested_bytes, changes, blocks,
payload_bytes, edges, memberships)`. Each aggregate limit is divided equally
across layouts, rounded down and capped at the corresponding `measure_edit_costs`
limit. Allow for the full retained inventory, including pre-edit history.
Uneven workloads can exhaust one layout's share. Missing evidence or
insufficient work budgets yield `incomplete` without partial rows.

Each layout is measured once on its verified preview. The ninth comparison
axis is `row.edits.added_bytes`: distinct new leaf and branch payload after
conversion. It excludes physical storage overhead. `max_edit_bytes` is an
inclusive ceiling on this axis. A layout that retains more overall can add
less payload during edits, so compare every row before pruning. Added block
counts are diagnostic. Results grant no execution authority.

### Apply a measured aligned file-length ceiling

For `compare_verified_cache_edits`, optionally supply `file_ceiling` using
`FileCeiling` and `AlignedEvidence` from `ozma_sdk.ozmapack_file_ceiling`.
Set `alignment` and an inclusive `max_length` in bytes. Supply `evidence` as
a tuple in layout order, shared across cache contexts. Each entry holds a
separately authorized, stable, read-only aligned `pack` and a tuple of trusted
catalog `points` from serial zero **through the current publication**. After
a repack start a new sequence. The comparison checks the logical history,
block identities and payloads against each corresponding compact preview.

With this option, `confirm(context, option, preview, request_sizes, evidence)`
must also confirm the aligned evidence and its live read grants for each cell
before and after evaluation. Budget the whole layout set with `max_points`,
`max_catalog_bytes`, `max_blocks`, `max_payload_bytes` and `max_rows` (logical
catalog rows). Their respective caps are 32,768 points, 4 GiB, 1,048,576 blocks,
4 GiB and 16,384 rows. Individual file-growth limits still apply. Missing
evidence or insufficient budgets withhold the comparison.

`row.growth.file_length` includes any unpublished suffix. Rows exceeding the
ceiling receive the `file_length` exclusion before the nine-axis frontier is
computed. This keeps equal-cost ties and allows an otherwise dominated layout
to qualify when its competitor is too large. The measurement describes the
given file only; it cannot predict allocation or the length of another export.

### Measure file length across aligned publications

Use `ozma_sdk.ozmapack_file_growth.measure_file_growth` on a stable, verified,
read-only local aligned package. Supply the package and expected package ID,
`expected_head`, `previous`, `max_blocks` (up to 32,768) and `max_catalog_bytes`
(up to 128 MiB across all catalogs). Begin with `previous=()` at serial zero.
After each publication, reopen, verify and pass the ordered tuple of every
earlier report's `point` from this file. The current point completes a run of
at most 1,024 publications. Start a new run after a repack. The two rotating
header slots cannot reconstruct missing checkpoints. Use trusted checkpoints
and ordinary aligned writes only, without imported or cloned extents.

`file_length` sums `reserved`, `retained_bytes`, `block_gaps`, `catalog_padding`,
`superseded_catalogs`, `point.length` and `suffix`. The suffix counts bytes
past the published end that a subsequent writer may truncate. `added_bytes`
is the portion of retained payload added by the latest publication, including
all payload at serial zero. A restoration can add a catalog without adding
payload. These observations do not measure device allocation, forecast future
catalog lengths or authorize cleanup.

After an interrupted publication, reopen read-only before attempting any
write. A reported failure can leave either the old head with a trailing
suffix or the new head already visible. Verify the observed head and serial
before extending the checkpoint sequence. Entering a writable workspace can
truncate the suffix even if the requested edit is later rejected as unchanged.
These observations concern process-visible state, not power-loss durability.

### Estimate an aligned snapshot prefix

For an independently authorized, trusted local aligned source on an idle,
stable handle, specify the intended destination alignment explicitly:

```python
from ozma_sdk.ozmapack_snapshot_estimate import estimate_aligned_snapshot

prefix = estimate_aligned_snapshot(pack, package_id, expected_head=head,
    alignment=4096, max_blocks=32768, max_bytes=128*1024**2,
    max_catalog_start=64*1024**2)
```

This models a fresh logical `snapshot` at that alignment, including all
stored blocks in digest order. Pass the source alignment to model the
default aligned snapshot. It does not model reflinks or `standalone`.
The three inclusive limits cover at most 32,768 blocks, 128 MiB of raw
payload, and a catalog start at most 2**63-1. Each admitted block is read
and hash checked. Invalid inputs, stale volumes and budget exhaustion raise.
`placements` records each digest, absolute start, length and preceding gap.
`reserved + block_gaps + payload_bytes == block_end` (exclusive), then
`catalog_padding` brings the cursor to `catalog_start`. The catalog itself
is excluded. This read-only operation performs no export or permission
check and predicts neither file size, allocation, scratch nor success.

### Check an exported aligned snapshot

If `snapshot` reports an error, the requested destination may already exist:
the filesystem link can succeed before the call returns. Inspect the path
read-only and verify any destination against the intended source and head
before deciding whether another export is needed. An exception alone grants
no authority to replace or remove the file.

After an independently authorized logical aligned export, open the source
and fresh destination as separate read-only local handles. Keep both files
and handles stable under exclusive control. Check access and logical history
separately from physical placement:

```python
from ozma_sdk.ozmapack_snapshot_readback import check_snapshot_readback

source.verify(expected=head)
result = check_snapshot_readback(source, destination, package_id,
    expected_head=head, alignment=4096, max_blocks=32768,
    max_bytes=128*1024**2, max_length=64*1024**2)
destination.verify(expected=head)
```

The helper requires a serial-zero aligned destination, recomputes the
source estimate, compares every stored digest and extent, checks the
destination payloads and requires the committed end to equal the descriptor's
file length with no suffix. The inclusive `max_length` applies to that final
length including the actual catalog. `max_blocks` and `max_bytes` are the
snapshot estimator limits per side. The returned report contains `estimate`,
`catalog_bytes`, `committed_end` and `file_length`. Errors raise without a
partial report. This check does not compare logical tables, verify history,
prove origin, check host permissions or authorize activation or removal.
Opening a volume extracts its catalog separately. No export, write or
cleanup is performed by the helper.

Repacking preserves logical pins. A protection assessment can therefore
still support a historical block on the new handle when given the old
bindings and observations together. That result describes the supplied
copies. It does not establish a copy at the destination. For a destination
claim, verify the destination and supply current bindings and observations
for its storage. If a location now names a different storage instance,
use its new incarnation; observations for the previous incarnation cannot
support it. Check any unchanged external copies on their own evidence.

Recompute cache claims separately with the complete ordered owner selection,
including historical references that still share a leaf. A retention denial
can prevent reuse even when recovery is supported. Neither assessment grants
read access; check live authorization on hits as well as misses.

### Measure retained payload from an edit trace

`ozma_sdk.ozmapack_edit_costs.measure_edit_costs` reads a trusted, verified,
stable local catalog after a caller-run trace. Supply an explicit base head,
current head and one `(resulting_head, requested_bytes)` tuple per workspace
or skipped request. Include every generation after the base, in order.
Repeat the preceding head for a no-op. Requested bytes are caller observations;
the catalog alone cannot recover original write lengths or skipped requests.

```python
cost = measure_edit_costs(pack, package_id, trace, base_head=base,
    expected_head=head, max_steps=64, max_requested_bytes=1048576,
    max_changes=128, max_blocks=4096, max_payload_bytes=16777216,
    max_edges=65536, max_memberships=65536)
```

The numerator for retained payload amplification is `cost.added_bytes`,
the distinct new leaf and serialized branch bytes first referenced after
the base. Divide by `cost.requested_bytes` only when positive. The per-step
breakdown counts a digest once across bindings, slots and history. A commit
can add no payload. `history_only_bytes` excludes all blocks still reachable
from live bindings. Metadata counts cover changes, generations and distinct
new revision IDs. These metrics exclude physical writes, alignment, journals,
SQLite page growth and staging. No edit, decision or publication is performed.

All budgets are mandatory. Hard caps: 1,024 trace steps, 128 MiB requested,
128 changes including pre-trace history, 32,768 distinct blocks, 128 MiB
retained payload, 262,144 child slots and 262,144 pin/block memberships.
Requires complete append-only SDK history without unreferenced block rows.
Invalid or incomplete traces, stale snapshots, and exhausted limits raise.

### Convert one resource between layouts

Choose a target layout and a logical byte budget before opening the workspace:

```python
point = pack.head
old = pack.resolve('index', at=point)
with pack.workspace(expected=point) as writer:
    revision = writer.relayout('index', layout='stream', expected=old.revision,
                               max_bytes=16 * 1024**2)
```

Use `layout='paged'` or `layout='grouped'` for those targets. `rep` defaults to `native`;
use the same representation for resolution and conversion. Only nonempty
`bytes` bindings are eligible. The writer preserves logical bytes and metadata,
rebuilds the target tree and returns its revision. The old generation stays
readable. Converting back can recover the original revision hash. Refresh any
revision-bound reviews or derived indexes. The target is explicit; v1 has no
source layout tag. An already identical tree raises `ValueError` after the
scan. Stale revisions and empty files are rejected before reading the body.

`max_bytes` is required, an integer from 0 through 2^63−1 inclusive. The
writer checks the full logical size before reading any blocks, including
shared zero ranges. It streams the entire permitted file in bounded chunks;
even a small sparse catalog can require substantial work. The limit is per
call and does not bound physical storage or transaction overhead. Stage only
one change per binding. Let errors leave the workspace to roll back the batch.

### Logical sparse edits

For paged `bytes` resources, these writer methods take `expected=revision`
and require `layout='paged'`. Each returns the new revision. Empty resources
can adopt this layout on growth. An edit that leaves the revision unchanged
(for example, punching an already zero range) raises `ValueError`.

* `truncate(key, size, ...)` discards a suffix or extends with zeros. The
  size must change. Regrowing a discarded suffix never recovers its bytes.
* `punch(key, offset, length, ...)` zeroes the intersection with the file.
  The intersection must be nonempty. File length stays fixed.
* `sparse_write(key, offset, data, ...)` writes 1 byte through 8 MiB and
  fills gaps beyond EOF with zeros. `patch` still requires an in-file range.

For grouped `bytes` resources, use `grouped_truncate`, `grouped_punch` or
`grouped_sparse_write` with the corresponding arguments above. Supply
`expected=revision`, `max_nodes` (0–32,768) and `max_edges` (0–262,144)
instead of a layout argument. The limits bound the distinct source nodes
and child slots accepted by the shape check for each edit. They do not bound output size
or replace integrity verification. Use a trusted local package. Growth from
empty adopts grouped layout; nonempty sources must already be grouped.
Nonempty results preserve the 16 KiB leaves and outer single-child branch.
For the same source inspection limits on paged resources, use
`paged_truncate`, `paged_punch` and `paged_sparse_write` with `expected`,
`max_nodes` and `max_edges`. The original three methods continue to require
`layout='paged'` and retain their existing validation. The limits cover the
initial shape check; rebuilding a partial subtree can reread its branches.

Stream resources support `stream_truncate`, `stream_punch` and
`stream_sparse_write` with the same arguments and source inspection limits
as their grouped counterparts. A stream of up to 65,536 bytes occupies a
single leaf. Extending past that boundary adds a branch; shrinking back
removes it from the new revision. Empty bindings can grow into any of the
three layouts. Nonempty all-zero resources retain their layout, so the
writer rejects edits using another layout's methods.

Budget each source inspection separately. Two edits of different bindings
that share one root each walk that root. Sum their node and edge counts;
include any separate preflight walks as well. By default the inspector decodes each
branch before testing its edge count, so a refused walk can decode the
branch that exceeds the limit, even with `max_edges=0`.

All nine layout-specific sparse operations accept `max_rebuild_edges`.
Passing a nonnegative integer makes `max_edges` strict during inspection
and separately limits decoded child slots during rebuilding. Each branch
read consumes its full slot count, even if another reference already used
the same branch. A rebuild can therefore require more slots than inspection.
Zero allows only edits requiring no branch decoding during the rebuild.
Omitting the keyword or passing `None` preserves the original behavior.

These limits exclude raw I/O, leaf contents and output construction. A late
refusal can follow block stores. Catching it inside the workspace can leave
unreferenced blocks if the workspace commits other edits.

For a read-only estimate on a trusted, stable local package, supply the
exact source pin and the intended edit. A write needs only the byte count:

```python
from ozma_sdk.ozmapack_sparse_estimate import estimate_sparse_rebuild

plan = estimate_sparse_rebuild(pack, package_id, pin, layout='paged',
    operation='sparse_write', offset=offset, length=len(data),
    max_nodes=node_limit, max_edges=edge_limit)
slots = plan.source.edges + plan.revalidation_edges + plan.rebuild_edges
```

For `punch` give `offset` and `length`; for `truncate` give only `size`.
The first term is work already done by strict preflight. The other terms
predict the current writer's source check and repeated rebuild reads.
Recheck predictions when the writer traversal changes. An estimate cannot
authorize an edit or establish that it will change the content. Check the
current head and revision, enforce independent writer limits and account
for retries separately. An unchanged write may consume the decoding budget
before it fails.

`plan.writer_leaf_reads` counts existing leaves read during rebuilding,
including repeated references to the same digest. `plan.writer_leaf_bytes`
sums their full source lengths. Overwriting a complete leaf reads it;
punching the same span skips it. A write beyond EOF can still read a short
old tail. These properties use the inspected geometry without loading any
payload. They do not verify the leaves.

To enforce a source byte ceiling, pass `max_leaf_bytes=plan.writer_leaf_bytes`
to the matching bounded write, truncate or punch method. All nine methods
accept a nonnegative integer per edit. Omitting it or passing `None` leaves
source leaf reads uncapped. The writer charges the full old length before
each read, independently of the branch limits. A refusal can follow earlier
block stores, so let it escape the workspace. Account separately for output
deduplication comparisons using the [output comparison limits](#limit-comparisons-against-existing-output-blocks).
Budget physical I/O and storage separately.

To publish edits to several bindings together, use one workspace and let
any edit failure escape its context. Catching a refusal inside the context
and exiting normally can commit earlier edits. After an aborted batch the
prior bindings remain visible. An aligned file can retain unpublished bytes
until the next workspace starts. Rollback does not undo external effects.

Repeated zero subtrees share storage. Explicit zeros and holes are
indistinguishable on read. Earlier revisions keep their blocks; these
operations do not promise physical reclamation or secure erasure. Checking
the layout traverses distinct branches, which can be expensive for dense
files. Bound logical sizes before exporting or restoring: a small catalog
can represent terabytes of data that a consumer may process in full.

## Wire contract

SQLite 3, application_id 0x4f5a504b (OZPK), user_version 1, UTF-8. The
normative table definitions are in `python/ozma_sdk/ozmapack.py` (`DDL`).
Reject other versions. Hashes are lowercase SHA-256 hex. `H(x)` for structured
records hashes compact UTF-8 JSON arrays, literal Unicode, no whitespace,
integers only for numeric fields. Metadata is a UTF-8 JSON object stored and
hashed as an opaque string. Writers use sorted keys. No normalization.

* Leaf = SHA256(0x00 || bytes), 0..65536 bytes. Empty resource = empty leaf.
* Branch = H(["branch", [[child_hash, byte_count], ...]]), 1..64 ordered
  children. Height decreases by one per edge. Readers check lengths and
  hashes on the traversed path. Tree shape contributes to revision identity.
* Revision = H(["revision", resource_id, representation_id, kind, metadata,
  root_hash, size, height]). The pair of logical IDs selects a representation.
* Change = H(["change", resource_id, representation_id, prior_revision_or_null,
  new_revision_or_null, prior_change_or_null, evidence]). Evidence is an opaque
  JSON string, never a grant. A null new revision retires the binding.
* Generation = H(["generation", package_id, sequence, parent_or_null,
  ordered_change_hashes]). Genesis is sequence 0, empty changes, null parent.
  Each batch atomically advances exactly one head. No duplicate binding in
  a batch. Select the most recent change at or before a generation per pair.
  A historical revision is immutable even after retirement.
* Optional path is metadata `path`. No implicit extraction, executable hooks,
  embedded credentials, authority or dependency fetching. Content profiles
  use `kind` and metadata. Typed relations, contracts, proposals and external
  references can be normal resources. Embedded Delta event payloads retain
  original points and ordered parents; package commits are transport history.

## Limits and trust

Signed 63-bit sizes, height at most 16, at most 4096 changes per transaction,
1 MiB metadata/evidence, 4096-byte nonempty identifiers. Fail closed on
unsupported required versions. Open read-only by default. Verify against a
separately trusted head before relying on origin. Hashes alone cannot assert
authorship or prevent rollback. No signing, confidentiality, remote mutation,
automatic merge or universal completeness claim in this profile. Use local
authorization for execution. Untrusted containers should be inspected with
current SQLite in a resource-limited process. Logical verification checks
reachable content and history, not unused SQLite pages or application truth.

## Profiles and interoperability vector

Ocelot native JSON may carry one `index:<representation>:<section>` resource
per section under the same ID. Its kind is `org.ozma.ocelot.ranges/1` and
metadata `source` pins the exact source revision. Records are 16 bytes:
unsigned little-endian 64-bit start and length. A changed source invalidates
old indexes. Rebuild on structured replacement. Relationships are empty-body
`org.ozma.relationship/1` resources with subject, predicate, object, status and
evidence metadata. References may be external. Delta events are UTF-8 JSON
`org.ozma.delta.event/1` resources, ordered under a single stream prefix by
20-digit zero-padded sequence and source point. They preserve ledger records,
not external blobs named by those records. Native arrays use row-major shape
and little-endian Python struct dtype `<d`, `<f`, `<q`, `<i`, `<H` or `<B`.

Package ID `vector`, one transaction with empty evidence object, resource
`greeting`, rep `native`, kind `bytes`, empty metadata object, payload hex
`68656c6c6f`:

* Genesis `83f9aede4dba616b2effa702a0f0faf5ae2fcc0c690cbedd51f027f4582aef20`
* Revision `2a965f5d13b1a8347a5101a69c85f5499a720da1f4464e8095dfe72185b6b8fb`
* Head `c3173279e142b947dc03fa3ddf9c6bbd436a0d8681f8ddf7427e2601c7f88630`

Python provides the writer and full verifier. Rust `ozmapack` is an independent
range decoder that checks the selected revision and traversed blocks. Verify
generation membership separately before trusting a package from another host.

Rust `Package::read` remains local-only. For a trusted Python thin export,
use `Package::read_thin` with a `ReadPin` naming the package, generation,
resource, representation and revision. Branches must be local and requested
leaves external. Each `LeafRequest` identifies the pin, digest, whole-leaf
size and requested slice. The caller must authorize every occurrence before
retrieval, including repeated digests, and return the entire leaf. The reader
checks its size and digest before copying the slice. A failed callback or
invalid reply aborts the range without returning partial bytes.

Reuse a mutable `LeafBudget` to bound cumulative calls and whole-leaf bytes.
Each callback consumes both allowances before dispatch, even on refusal.
Any provider retries or recovery fragments need their own limits. Reads clip
at EOF and accept requests up to 8 MiB. A verified historical read says
nothing about the current head or the file now bound to a pathname.

See also the [draft distribution and update process](ozmapack-update.md).
The [compatibility adapters](ozmapack-compat.md) capture Snap, Flatpak and AppImage content for offline inventory.
