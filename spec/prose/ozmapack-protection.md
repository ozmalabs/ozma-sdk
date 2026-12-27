# OzmaPack block protection evidence (experimental Python assessment)

`ozma_sdk.ozmapack_protection` answers a narrow question: given authorized
observations at one instant, is there evidence for reconstructing one v1
block now and after any combination of up to `losses` named domain failures?
This is a read-only assessment. It creates no copies, fragments, policies,
leases or wire records. It does not verify provider statements or run a codec.

## Scope and inputs

### Which requirements apply to a shared block?

`ozma_sdk.ozmapack_requirements.project` maps selected declarations to the
blocks they depend on. For example, to inspect two revisions sharing data:

```python
from ozma_sdk.ozmapack_requirements import Request, Requirement, project

requests = [
    Request(active_pin, Requirement('active/v1', (('site:A',),), (('ram', 'allow'),))),
    Request(retained_pin, Requirement('retained/v2', (('rack:1', 'rack:2'),), (('ram', 'deny'),))),
]
view = project(pack, pack.id, requests, scopes=('ram', 'peer'))
```

Each pin is an explicit [snapshot binding](ozmapack-storage.md#shared-block-dependencies).
Use a unique declaration ID per request or `None` for missing guidance.
Each survival clause describes simultaneous losses. Preserve all clauses;
these are requested conditions, independent of the observed recovery report.
Optional `jurisdictions` list the permitted locations for every durable copy.
An empty intersection of supplied restrictions signals incompatibility.
Cache rows list request indexes for `allow`, `deny` and `unspecified` per
scope. Follow indexes back to `view['pins']` for declaration provenance.

Even a selection covering every block can omit another binding to a shared
leaf. `all_selected_allow` describes the selection only. The report grants
no authority to cache, delete, move or reduce protection. Never use it as an
authorization callback. Retirement does not supersede retained declarations.

### Compare named losses for one pinned block

Use the same authorized selection as `project`. Select a request by its
zero-based index and a child path within its tree. For example, with two
durable copies on separate domains X and Y, loss of either alone can be
supported while the simultaneous loss of both is unproven:

```python
from ozma_sdk.ozmapack_protection import assess_scenarios
from ozma_sdk.ozmapack_requirements import Request, Requirement

requests = [Request(pin, Requirement('retention/v1', (('X',), ('X', 'Y')), ()))]
result = assess_scenarios(pack, package_id, requests, scopes=('ram',),
                          index=0, path=(0,), now=now, losses=1,
                          bindings=bindings, observations=observations)
counts = result['count_assessment']
for clause in result['named']:
    sources = [result['requests'][i].requirement.source for i in clause['requested_by']]
    print(sources, clause['simultaneous_losses'], clause['unknown_domains'], clause['survival'])
```

`count_assessment` is the unchanged `assess` report, including the exact
block, time, eligible evidence, cache observations and exclusions. `losses`
controls only its count-based check. Each `named` row evaluates one complete
set of simultaneous losses against the same eligible durable rows, even if
the set exceeds `losses`. Domain labels are exact. A label absent from the
eligible durable domain set stays in `unknown_domains` and makes the clause
`unproven`. It may be missing, stale, cache-only or outside this selection.
Never substitute the size of a clause for its labels. No named result
establishes coverage of other combinations.

`selected` includes all request indexes for the exact generation, resource,
representation and revision. `declarations` summarizes these requests;
the same clause in different orders is reported once with all its sources.
`survival_unspecified` in that summary preserves missing guidance. An empty
`named` tuple makes no claim. `other_references` lists supplied references
to the same digest at other pins; their clauses are **not assessed** here.
`shared_declarations` retains the full selected digest summary, including
cache disagreements and jurisdiction conflicts. Assess other pins separately
with their own observations. No cache or jurisdiction compliance, authority,
complete inventory of owners or aggregate policy verdict follows.

The dependency inventory and evidence checks apply before reporting. The
selection is limited to 128 requests with up to 16 clauses of 16 labels each,
so at most 2048 distinct named sets are checked. The count check keeps its
own scenario cap. Invalid evidence or exceeded limits abort the whole call.

### Check owner eligibility before comparing measured selections

The opt-in Python helper `compare_eligible` compares supplied measurements
for one stable, read-only compact package. Use it only when every selected
resource root is itself a leaf (height zero). The dependency walk allows
**zero child edges**. A stream of exactly 65,536 bytes fits; a longer stream
has a branch. Even a one-byte nonempty paged or grouped resource has a
wrapper and is rejected. Check the actual root shape before building a trial.

Supply a `Gate` with the full selection-switch manifest, package ID and
head, ordered owner requests and count depths, cache scopes, assessment
time and one `Placement` per candidate in manifest order. Include inactive
historical owners and candidates you expect to fail. Use a unique
`Requirement.source` for each declaration. Owners may repeat a pin. Give
each owner its own observations, even for identical pins. Named clauses
belong to their original `requested_by` indexes; count depths apply
individually. A domain missing from eligible durable evidence leaves the
corresponding named loss unproven. Cache observations and successful reads
cannot establish durable survival.

Each placement supplies one `LeafPlan` per distinct selected digest, one
`Binding` per location with explicit dependencies, and the staged locations
including rotations. Each `Submission` pairs measured `Evidence` with an
observation tuple per owner. Follow plan order: complete copies, then each
XOR group's slots. Use the location as binding identity and slot, and the
expected attempt as incarnation. Reports valid at the assessment time for
one physical slot must agree on role and any asserted state. An unknown
state supplies no positive evidence. An empty replica still occupies a slot.

```python
from ozma_sdk.ozmapack_domain_eligibility import compare_eligible

result = compare_eligible(pack, gate, submissions,
                          confirm=confirm_batch,
                          confirm_schedule=confirm_measured_run)
```

`confirm_batch(stage, gate, submissions)` must independently verify the
entire immutable batch at `start` and `release`. Check the trusted roster,
owner pins and obligations, placement and attempt identities, complete
dependency inventory including shared failure domains, observation sources
and validity, staged changes, logical demand, policies, grant epoch and
measured evidence. `confirm_measured_run(stage, request, receipts)` must
bind each selection to the actual guarded trials, handle lifetimes, ordered
reads, admission decisions and counters, including refill and projection
costs. Both callbacks must return literal `True`. Use bounded, non-reentrant
callbacks and stable inputs. IDs and matching counters alone cannot prove
provenance or failure independence.

The helper accepts 2–8 submitted alternatives, 1–16 owner requests, at
most 16 distinct leaves and 128 locations per placement, 32 locations per
leaf, count depths 0–3 and up to 16 schedules of 16 phases. Underlying
scenario and validation limits still apply. Supply every receipt even for
an ineligible candidate. Missing required rows yield `incomplete` without
a ranking. Malformed, conflicting or out-of-bounds inputs can raise;
failed attestation raises `PermissionError`.

Inspect `gaps` for owner-specific exclusions. `unproven` means no candidate
met all survival requirements. `infeasible` means at least one met them
but none fit the budgets. `complete` returns a feasible frontier, including
the case of one eligible candidate. Never duplicate a candidate to fill
the roster. With `same_policy=True`, dominance and ties are evaluated
within each exact policy sequence. The result has `authority='none'`.
It grants no permission to retain, place, repair or switch data.

### Check destination evidence for one pinned block

Old copies can keep a combined assessment positive while a selected set of
new slots lacks enough fragments. Supply one exact `Request` and a nonempty
tuple of up to 128 distinct `(binding, incarnation, slot)` triples. Use the
actual scoped identities from the authorized snapshot. No field is a wildcard.

```python
from ozma_sdk.ozmapack_protection import assess_destination

view = assess_destination(pack, package_id, request, path=(0,), scopes=('ram',),
                          destinations=(('X', 'v2', 'new'), ('Y', 'v2', 'new'),
                                        ('Z', 'v2', 'new')),
                          bindings=bindings, observations=observations, now=now, losses=1)
for side in ('combined', 'destination'):
    counts = view[side]['count_assessment']
    print(side, counts['recovery'], counts['survival'], view[side]['named'])
```

`path=()` selects the root. The full snapshot must pass `assess` for the
same generation, revision and block before filtering. Conflicting rows
outside the selection also abort the call. `combined` covers all supplied
observations; `destination` uses exact matches only. It recomputes current
recovery, count survival and each named loss using only eligible destination
evidence. A label known only from old copies remains unknown here. Cache rows
stay separate and never supply durable recovery. The two results do not
establish independent physical placement or complete coverage.

`missing` lists triples without a matching observation. A matched stale,
unknown or unavailable row appears under `excluded` with its reason. An old
incarnation never fills a request for a new one. `observation_indexes` points
into the original `observations` tuple in input order, including matched cache
and excluded rows. The report retains the full supplied snapshot, including
unselected evidence; restrict disclosure accordingly. Named `requested_by`
indexes refer to the single request at index 0. Missing slots remain visible
even if other slots suffice. No plan comparison, policy approval, cutover or
authority to delete old copies follows from any outcome.

### Assess one complete stored resource tree

`assess_resource` takes one `Request` with an exact generation, resource,
representation and revision. Supply the trusted package ID and a flat tuple
of authorized observations for that pin. For example:

```python
from ozma_sdk.ozmapack_protection import assess_resource

report = assess_resource(pack, package_id, request, scopes=('ram',),
                         bindings=bindings, observations=observations,
                         now=now, losses=1)
for digest in report['count_gaps']:
    row = report['blocks'][digest]
    print(digest, row['kind'], row['evidence'], row['count_assessment']['excluded'])
```

One committed local dependency inventory supplies every distinct digest,
including the root, intermediate branches and empty or repeated leaves.
Each digest has one `blocks` row with `count_assessment` and `named` as in
the single-block report. A repeated reference adds no independent evidence.
The binding snapshot is shared. Evidence IDs and (binding, incarnation, slot)
identities must be unique across the report; an encoding group belongs to
one original block. Foreign or conflicting observations abort the report.

`recovery` requires evidence for every block now. `count_survival` requires
every block to survive the count budget. `recovery_gaps` and `count_gaps`
identify failing digests. Each named result independently requires every
block to support that simultaneous loss set; see its `gaps` and each block's
`unknown_domains`. Only labels in that block's eligible durable evidence
are known. `requested_by` refers to the single request at index 0. With no
named clauses, `named` is empty and `declarations['survival_unspecified']`
retains the missing guidance. No combined policy verdict follows.

If the evidence source cannot assess particular digests, pass them in
`unsupported=(...)` without observations for those blocks. A digest with
no rows otherwise reports `missing`. Cache-only or excluded rows give
`no eligible durable evidence`; inspect `cache` and `excluded` for details
including stale attestations. `observed` means some durable evidence exists;
it can still be insufficient for recovery. Even perfect leaf coverage cannot
establish recovery of a missing branch. Unreadable or corrupt local trees
abort inventory rather than yielding a partial result.

Limits: the existing inventory caps (8192 distinct blocks, 65536 edges and
65536 memberships), 128 bindings, 8192 observations total, 128 per block,
8192 unsupported digests, and existing per-block scenario bounds. The sum
over blocks of (possible count cases + distinct named clauses) times the
larger of one and the eligible durable row count must not exceed 1,000,000.
Exceeding limits raises an error without a partial success.

Coverage is the selected stored tree only. **Catalog and bootstrap are
excluded**, as are decoding keys, external links, other revisions and any
proof of application-level recovery. This report grants no authority and
performs no placement, repair or reconstruction.

### Which stored byte ranges depend on a gap?

Keep a trusted single-pin `dependencies` inventory and the matching
`assess_resource` report from the same snapshot. For a resource of at least
six bytes, inspect the first six and last four bytes:

```python
from ozma_sdk.ozmapack_ranges import assess_ranges

size = inventory.blocks[report['root']].logical_bytes
view = assess_ranges(inventory, report, ((0, 6), (size - 4, 4)), now=now)
for row in view['ranges']:
    for digest in row['recovery_gaps']:
        detail = view['gap_details'][digest]
        print(row['offset'], digest, detail['kind'], detail['evidence'])
```

Supply a tuple of 1–128 nonempty `(offset, length)` pairs within the stored
representation. Ranges are half-open and never clipped. Empty files have no
eligible ranges. The result keeps input order and duplicates. Each row lists
distinct dependencies including the root and all intersecting ancestors.
For example, if the same branch supplies both middle regions of a four-region
tree, its absence affects either middle region and any range crossing into
one. The prefix and tail can still have supported recovery.

`recovery_gaps`, `count_gaps` and the `gaps` for each named loss set are
separate intersections with the whole report. `gap_details` references the
original affected block rows, including unknown domains, exclusions and
unsupported evidence. Treat both reports as immutable. An unproven range may
still read successfully. A supported range grants no access and says nothing
about live reader budgets, other bytes, catalog or bootstrap recovery. This
does not map decoded offsets, reopen a package or renew evidence.

Pass the actual assessment clock instant as `now`. Changed time, different
pin, incompatible tree or inconsistent summaries require a fresh assessment.
Use trusted inputs only: structural checks cannot authenticate a report,
detect undisclosed revocations or establish that a historical pin is current.
The caller must independently check intent, freshness and access scope.

The projection checks the bounded inventory once and uses ordered child
lengths. Fully covered subtrees are visited once per range; partial visits
use their own offsets. No logical sparse expansion or payload I/O occurs.
At most 65536 range/digest memberships and 1048576 child-slot examinations
are allowed across a call. Invalid or excessive requests raise `ValueError`
without a partial report.

### Assessing observations

```python
from ozma_sdk.ozmapack_protection import identify, assess

scope = dict(at=point, expected=revision, rep='native', path=())
block = identify(pack, 'data', **scope)
report = assess(pack, 'data', **scope, now=20, losses=1,
                bindings=(), observations=())
assert report['block'] == block
assert report['recovery'] == report['survival'] == 'unproven'
```

Use an independently trusted package generation and revision. `path=()`
selects the root; `(0, 2)` selects the third child of its first child.
The SDK resolves the binding and checks each traversed block with the v1
reader, including the selected leaf or branch. A branch digest covers its
serialized child list; its logical size is the subtree size. Protect the
actual encoded block bytes. Repeated references identify the same block in
that revision. A readable block supplies **no placement evidence**. Missing
local blocks, provider-backed volumes and external block resolvers are
unsupported. Use an already authorized local package. This is neither full
package verification nor a report on the catalog, keys, or other blocks.

Use the [dependency inventory](ozmapack-storage.md#shared-block-dependencies)
to find shared blocks among selected bindings. A matching digest alone does
not transfer an observation to another revision or generation. Assess each
scope separately, including shared branches and metadata dependencies.

Supply tuples of `Binding` and `Observation` records. Both need unique
evidence IDs, a source, and integer observation and expiry times in the same
caller-defined clock as `now`. Validity is `[observed, expires)`. The caller
must authenticate evidence, enforce access scope, resolve revocations and
provide a consistent snapshot of current incarnations and dependencies.
Do not supply an intent, dispatch receipt, reservation or configured replica
count as an observation. Never derive a proof from a path or a cache policy.

* `Binding.identity` is a provider-scoped opaque storage identity, with a
  separate `incarnation`. Supply the **complete** overlapping domain tuple
  for each binding. Use consistent scoped IDs for all shared dependencies,
  e.g. `('site:west', 'power:bus-1', 'node:7')`. Include backing and recovery
  dependencies; an outage of any one label removes that binding. If a
  dependency is unknown, supply `None` for the tuple. Omitted common risks
  or aliases can produce false independence. No topology is inferred.
* `Observation` binds the exact `Block`, binding identity, incarnation and
  scoped storage slot. Give each slot one current observation. `verified`
  means the caller has evidence of present usable, integrity-checked bytes
  with the claimed role. `unknown` and `unavailable` never qualify. Use
  `role='durable'` only with separate retention evidence. `role='cache'`
  records present cache evidence separately, even for a complete block;
  this implies no reservation or durable recovery. A stale cache is excluded.
* Explicit `fragment=None` means a complete copy. Otherwise `Fragment`
  identifies a unique immutable encoding instance (`group`), versioned
  scheme (`codec`), threshold `k`, total `n`, zero-based index and verified
  fragment digest. Only attest an **any k distinct indices** scheme with
  evidence linking each fragment to the exact original block, parameters
  and recoverable decoding context. Use different group IDs across encoding
  runs. Fragment digests alone cannot establish that relationship. Repeated
  copies of an index provide alternative locations for that index only.
  Indices from different groups never combine. Unsupported coding semantics
  must be withheld or marked unknown by the evidence adapter.

## Reading the report

`requested_losses` is an input. `recovery` checks the empty failure set;
`survival` checks that set and all losses through the requested count. Each
case may use a different full replica or independently sufficient group.
`supported` is conditional on the supplied evidence. `unproven` signifies
insufficient evidence, including unknown coverage; it never proves data loss.
`first_gap` is `()` for no demonstrated current route, a smallest failing
domain tuple for a survival gap, or `None` on success. `checked` counts cases
examined through the first gap. `domains` lists modeled durable labels.
`durable` and `cache` retain observation/binding pairs; `excluded` contains
observations with reasons. Protect reports like the scoped evidence. Reassess
after invalidation, topology changes or expiry. There is no authority to act.

For example, in the synthetic tests A holds a full copy on power X. B and C
hold indices 0 and 1 of one 2-of-3 group, both on power Y. Losing X leaves
B+C; losing Y leaves A. Losing X and Y together leaves no demonstrated route.
Replacing A with a cache leaves current recovery via B+C but loses the
one-domain guarantee. No fixed disk type, replica count or stripe is assumed.

## Checking locations across leaves

Before preparing pieces, pass every `(leaf_digest, LeafPlan)` declaration
in the intended storage namespace to `validate_plan_set`. Use a list or tuple
so that repeated declarations remain visible. Converting to a dictionary
first could silently replace an earlier plan for the same digest.

```python
from ozma_sdk.ozmapack_plan_set import validate_plan_set

checked = validate_plan_set(entries, scope='archive/batch-7')
for digest, plan in checked.plans.items():
    print(checked.references[digest], plan.length)
```

Repeated references require identical ordered plans. The result retains
their input indexes and lists each digest once. Different digests must not
reuse any location ID, even across replica and fragment roles, or share a
coding group ID. The defaults allow up to 8192 entries, 65536 locations
and 4 GiB of declared piece lengths including padding. Lower these bounds
with `max_entries`, `max_locations` and `max_piece_bytes` respectively.

The scope labels this call only. The check cannot detect aliases, concurrent
writers or omitted plans. It neither reserves locations nor establishes that
distinct IDs have independent failure domains. Verify actual leaf bytes
during preparation and obtain separate evidence for storage and retention.

### Checking plans against selected resources

For a trusted local package, compare the submitted plans with the leaves
reachable from an explicit set of authorized pins:

```python
from ozma_sdk.ozmapack_plan_coverage import plan_coverage

coverage = plan_coverage(pack, expected_package, pins, entries, scope='archive/batch-7')
if not coverage.exact:
    print(coverage.missing, coverage.extra, coverage.mismatched)
```

An empty declaration list reports every selected leaf missing. Malformed
plans raise an error. `mismatched` maps digests to required and declared
lengths. `leaves[digest].references` indexes the supplied pins, whereas
`plan_entries[digest]` indexes the supplied declarations. A shared leaf
needs only one matching plan. An exact match covers only selected leaves;
it establishes neither availability nor permission to remove any copy.
Check `branches` and catalog recovery separately.

When changing redundancy, check the destination independently. For example,
two valid pieces of a three-piece XOR group can restore the leaf, but losing
either surviving piece would break that route. Including healthy old replicas
can hide this gap. Keep the previous route available during staging, check
new pieces by readback and assess destination-only observations against the
required failures before considering any separately authorized retirement.

### Comparing plans before staging

Use the same ordered pins and storage namespace for both sets of plans:

```python
from ozma_sdk.ozmapack_transition_plans import compare_plans

change = compare_plans(pack, expected_package, scope='archive/batch-7',
                       source_pins=pins, source_entries=old_entries,
                       destination_pins=pins, destination_entries=new_entries)
if change.has_conflicts:
    raise ValueError('resolve location or encoding group conflicts before staging')
```

Both plans must cover the selected leaves exactly. `retained` locations
keep their digest, role, group and piece length. `fresh` locations appear
only in the destination; `source_only` locations appear only in the source.
`conflicts` maps reused locations to incompatible old and new pieces.
`group_conflicts` identifies encoding groups reassigned to another leaf,
even when every location changed. Inspect both sets before staging.

Location IDs cannot reveal aliases or concurrent reservations. A fresh ID
does not prove a location is vacant, and a source-only ID is not permission
to delete data. Check actual destination observations separately with
`assess_destination`, including any retained pieces relied upon for recovery.

## Preparing mixed external leaves

`prepare_leaf` accepts one complete leaf and an explicit plan. A caller
can select a different plan for each digest supplied by `Package.thin`.
For example, prepare a full copy and a two-data-piece XOR group for one leaf:

```python
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup

group = XorGroup(f'{key}:group', (f'{key}:left', f'{key}:right', f'{key}:parity'))
plan = LeafPlan(len(data), copies=(f'{key}:full',), groups=(group,))
pieces = prepare_leaf(key, data, plan=plan)
```

The result is a read-only mapping of location IDs to immutable bytes.
Preparation checks the original digest and length (0 through 65536 bytes),
requires at least one alternative, and accepts up to 32 distinct slots.
Every group must have all three slots. Callers own location uniqueness
across leaves, storage, verification and retention of the plan. Equal
pieces can share memory. Preparing bytes creates no durable copies or
placement evidence. Keep the source until recovery is independently verified.

## Reading mixed external leaves

`ozma_sdk.ozmapack_reader` is an optional read adapter for a thin package.
The caller supplies an authorized plan per leaf digest. For example, one
leaf can have two copies and the next a single parity group:

```python
from ozma_sdk import Package
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup, leaf_reader

plans = {
    first_digest: LeafPlan(4096, copies=('A:0', 'B:0')),
    tail_digest: LeafPlan(1001, groups=(XorGroup('tail-v1', ('A:1', 'C:1', 'D:1')),)),
}
reader = leaf_reader(authorize=check_live_access_and_presence,
                     plan=plans.__getitem__, fetch=fetch_piece, max_fetches=8)
with Package.open(thin_path, blocks=reader) as pack:
    pack.verify(expected=independently_retained_head)
```

Supply plans for all external leaves, including retained history and empty
leaves. `fetch_piece(location, length)` must enforce access, bound transport
and return exact bytes. Raise `Unavailable` for authorized missing pieces;
permission denial must raise `PermissionError` and stops fallback. The reader
checks live authorization before planning and before each fetch. With the
[optional cache](ozmapack-storage.md#optional-volatile-cache-for-thin-reads),
pass the same live check to the cache because hits bypass the adapter.

Whole copies are tried first, then groups independently. Each group stores
the first half rounded up, the second half padded on the right with a zero
byte if necessary, and their bytewise XOR. Any two valid pieces suffice.
Use `None` for an absent slot. Candidates must match the original leaf ID.
Each invocation permits 1–32 fetches (default 8), including failed attempts.
Plans describe existing data; this adapter does not write, place or repair it.

A valid prepared plan can exceed the reader's budget. For example, six
missing copies followed by an XOR group with missing D0 consume seven
attempts before D1. The default reader fetches D1 on attempt eight and
raises `Unavailable` before parity. With `max_fetches=9` and continued
authorization, valid D1 and parity recover the leaf. If D0 is known absent,
marking that slot `None` in the **read** plan saves one attempt. Preparation
still requires a complete group. Omit known absent copies from a read plan;
keep each group's D0, D1 and parity positions fixed.

Protection assessment evaluates the supplied evidence independently of
fetch order, the per-invocation budget and live grants. Even a `supported`
route may be unreachable in that invocation. Budget exhaustion alone cannot
establish data loss. A larger budget never overrides a denial.

## Preparing one missing piece

Supply the original complete `LeafPlan`, including the location to rebuild:

```python
from ozma_sdk.ozmapack_rebuild import prepare_missing_piece

piece = prepare_missing_piece(key, plan=plan, location=f'{key}:parity',
                              authorize=check_live_access_and_presence,
                              fetch=fetch_piece, max_fetches=8)
```

The helper excludes the target ID from all source reads, recovers the leaf
through the bounded reader, checks its identity and returns only the selected
piece as immutable bytes. The caller must ensure source locations do not alias
the target. A denied read stops the operation. Missing sources and failed
attempts consume the same fetch budget as successful reads. The caller owns
any subsequent write and verification. Do not count the returned bytes as
evidence that the target has been repaired.

### Checking a staged replacement

After staging a piece, use a fresh read of the target to check its identity
and contents against a new reconstruction from the surviving sources:

```python
from ozma_sdk.ozmapack_readback import check_staged_piece

check_staged_piece(key, plan=plan, location=f'{key}:parity', stage=attempt_id,
                   authorize=check_live_access_and_presence, fetch=fetch_piece,
                   authorize_target=check_stage_access, readback=read_stage)
```

`check_stage_access(key, location, stage)` must return `True` for the current
attempt. `read_stage(location, size)` must return a `PieceReadback` containing
the key, location, staging ID and bytes observed together at the target.
Use a unique ID for each attempt. Never fill in the identity from the expected
values or serve the read from cache. The caller must prevent aliases between
surviving sources and the target and enforce timeouts. The source fetch limit
excludes the single target read. Failure raises an exception; returning `None`
confirms a point-in-time match only. Publication, retention and independent
placement still require separate evidence.

Package verification can reconstruct a leaf using both data pieces without
reading its parity piece. Damaged parity can therefore go unnoticed until a
data piece is lost. Check every staged piece separately, then verify the
destination package against the expected head to cover retained revisions
that a current read may never touch.

### Checking a complete staged leaf plan

```python
from ozma_sdk.ozmapack_batch_readback import check_staged_pieces

report = check_staged_pieces(key, plan=plan, stages=attempt_ids_by_location,
                             authorize=authorize, fetch=fetch,
                             authorize_target=authorize_target, readback=readback,
                             max_fetches=8, max_total_reads=288)
```

Supply a unique, non-reused attempt ID for each staged location. The checker
visits replicas first, then both data pieces and parity in each XOR group.
For each target it rebuilds the expected bytes without fetching that location
and compares a fresh target read using `check_staged_piece`. The caller must
prevent aliases and bound each callback. A lone replica has no independent
source from which to rebuild it. Missing IDs produce `missing_stage` without I/O.

Each row of `report.checks` records the location, stage, outcome, source fetches
and target reads. `source_limit` applies per target; `total_limit` counts all
source and target attempts, including misses. Unavailable sources or targets,
wrong identities and mismatched bytes remain distinct. Access denial or
interruption aborts the call. `report.all_matched` requires a match for every
slot at its individual check time. It cannot establish simultaneous availability,
durability, or permission to publish or retire pieces.

### Checking staged pieces against an independent original

When the caller already has an authorized original leaf and its independently
trusted digest, it can check even a single replica without another source slot:

```python
from ozma_sdk.ozmapack_source_readback import check_staged_from_source

report = check_staged_from_source(
    key, original, plan=plan, stages=attempt_ids_by_location,
    authorize=authorize, authorize_target=authorize_target,
    readback=readback, max_total_reads=32)
```

The helper verifies the digest and prepares all expected pieces once before
target I/O. Supply a distinct stage ID per location. `readback` must return a
fresh `PieceReadback` with the observed identity and bytes together. Both
grants are checked before accepting each read and again after it returns,
including an authorized `Unavailable` response. Denial aborts the operation.
The budget counts target attempts, including misses. The shared batch report
records zero source fetches because the caller supplied the original bytes.

The caller must establish the original's independence and freshness. A match
does not show that a surviving sibling can reconstruct the target. Use
`check_staged_pieces` separately to test that property.

### Scrubbing a selection of leaf plans

Use `scrub_plans` to check the supplied plans against independent originals
under one read budget. Pass an authorized, stable local catalog and every
pin relevant to this check, including retained revisions:

```python
from ozma_sdk.ozmapack_plan_scrub import scrub_plans

report = scrub_plans(
    local, expected_package, pins, entries, scope='archive/batch-7',
    stages=attempt_ids_by_location, authorize=authorize,
    original=read_original, authorize_target=authorize_target,
    readback=readback, max_reads=256, max_bytes=4 * 1024**2)
```

Plans must cover the selected leaves exactly before external reads begin.
`read_original(digest, size)` supplies independent bytes once per distinct
leaf checked. The helper compares fresh targets in plan order. It stops at
the first budget gap and skips an original if even its first staged target
cannot fit. Missing stages remain unchecked. Both budgets count attempted
external reads, including misses, at their requested lengths. Local catalog
traversal is separately bounded. Callers must bound their own I/O.

Use `all_matched` as the success condition. `unchecked` lists unattempted
targets; `unconfirmed` also includes failed comparisons. `partial` means a
mix of attempted and skipped targets, so it is false even when none were
attempted. `limit_hit` identifies an exhausted read or byte budget. Denial
or interruption aborts the call. No result certifies omitted references,
branch or catalog recovery, durability, or permission to repair data.

### Project cache claims for larger selections

`ozma_sdk.ozmapack_cache_projection.project_cache_claims_large` accepts the
same declarations, scopes and partitions as `project_cache_claims`. Supply
`max_blocks`, `max_edges` and `max_memberships` for `dependencies_large`,
plus `max_claims` from 0 through 65,536. After local inventory traversal,
the projection counts every leaf and referring declaration pair before
expanding claims. Duplicate references and bypass decisions count. Exceeding
any budget raises without returning a partial projection.

Include all relevant owners in one call. Splitting by partition can hide
disagreements that require bypassing the cache for a shared leaf. Projection
does not populate a cache, grant access or prove that every owner was supplied.

### Estimate requirement expansion before building summaries

Call `ozma_sdk.ozmapack_requirement_cost.requirement_cost` on the complete
authorized local selection to count rows and references without constructing
the per-block summaries. For example, with caller-selected limits:

```python
cost = requirement_cost(
    pack, package_id, requests, scopes=('ram', 'disk'),
    max_blocks=8192, max_edges=65536, max_memberships=65536,
    max_scope_rows=16384, max_cache_indexes=131072,
    max_survival_occurrences=262144, max_survival_labels=4194304)
```

The first three limits apply to `dependencies_large`. Each distinct block
contributes a row per scope, and each referring request contributes an index
per scope for that block. Survival budgets count all clauses and labels per
membership before combining equivalent scenarios. `survival_rows` counts
distinct scenarios per block; `requested_by_indexes` counts their referring
owners. Exceeding a limit raises without returning a partial result.

These counts describe the supplied selection only. They confer no authority,
do not change the standard projector's limits and cannot guarantee that an
expanded report fits memory.

### Build a bounded requirements report

`ozma_sdk.ozmapack_requirements.project_large` accepts the same arguments as
`requirement_cost` and returns the same report format as `project`. It checks
all seven budgets before building summaries, using the same local inventory
for both steps. It performs its own traversal even after a separate cost call.

| Required limit | Maximum for `project_large` |
| --- | ---: |
| `max_blocks` | 12,288 |
| `max_edges` | 131,072 |
| `max_memberships` | 32,768 |
| `max_scope_rows` | 16,384 |
| `max_cache_indexes` | 65,536 |
| `max_survival_occurrences` | 16,384 |
| `max_survival_labels` | 65,536 |

These limits allow more distinct blocks than `project` but fewer memberships.
Repeated pins can therefore exceed this report's budget even if `project`
accepts them. Keep shared owners together: splitting requests can conceal
conflicting requirements. A limit violation raises without a partial report.
The report describes requested protection; it grants no authority and does
not establish recoverability or bound process memory in bytes.

### Count protection pieces across retained revisions

Use `account_history` with two nonempty groups of authorized pins from one
stable local catalog. Include intermediate revisions if they must remain
protected. Supply a single complete plan for each distinct leaf in the union.

```python
from ozma_sdk.ozmapack_history_accounting import account_history

report = account_history(
    pack, package_id, baseline_pins=archive, current_pins=working_history,
    entries=union_entries, scope='archive', max_blocks=8192, max_edges=65536,
    max_memberships=65536, max_entries=8192, max_locations=65536,
    max_piece_bytes=1024**3)
```

`baseline_only`, `shared` and `added_only` classify leaves by which groups
reference them. Each leaf's entire plan is counted once in `union`, including
replicas and all coding groups. `padding_bytes` is already included in
`data1_bytes`. Missing or conflicting coverage and exhausted budgets raise.

`added_only.piece_bytes` excludes additional coding or replicas on shared
leaves. To measure the net change, independently validate and cost the prior
plans and subtract their total from `union.piece_bytes`. Compare plans for
the same pins separately to identify changed locations. Counts exclude file
headers, allocation and branch protection. They grant no authority to move,
replace or retire any piece.

### Budget changes to existing protection plans

`ozma_sdk.ozmapack_history_plan_delta.history_plan_delta` takes the pin groups,
scope and limits of `account_history`. Replace `entries` with two ordered
declaration lists: `baseline_entries` covering the baseline pins alone and
`union_entries` covering both groups. Supply `max_staged_bytes` from zero
through 4 GiB. Both declarations must use the same location namespace.
Plan limits apply separately to each list; the inventory is traversed once.

`total.staged_bytes` charges every fresh piece in full, including padding.
`shared.staged_bytes` includes new protection on digests referenced by both
groups. `total.net_bytes` subtracts pieces omitted from the proposed plan.
For example, moving a two-byte parity piece to a fresh location requires
two staging bytes even though the net change is zero. Conflicting location
or coding group identities and incomplete coverage raise.

`source_only` records proposed omissions. It gives no permission to delete
pieces or count their space as available. Check protection requirements and
actual readback separately before making any decision.

## Recovery boundary

Reopening a package and comparing its head string cannot establish that all
change rows and payloads survived. Run `verify(expected=...)` with a trusted
head retained separately. Without that pin a consistent older generation
can pass. Preserve the compact catalog and reachable history. Thin snapshots
still need their external leaves; verify a hydrated `standalone()` copy
before relying on it independently. Aligned volumes also need a valid root
record, its matching catalog and extents at the recorded offsets. Multiple
roots can share extents. External link targets need separate verification.

## Refusal and bounds

The SDK rejects inconsistent block scope, ambiguous slots or bindings,
reused evidence IDs, conflicting group parameters or index digests, and
invalid input. Unknown domains, unavailable observations, old incarnations
and expired evidence cannot satisfy durable claims. Contradictory input can
invalidate the assessment even if a conflicting row is stale. Limits: v1
depth 16, 128 bindings and 128 observations, 16 domains per binding, 64
distinct eligible domains, 256 fragments per group, 8 requested losses,
4096 scenarios including the healthy case. Each case visits at most 128
eligible rows. Excess work raises `ValueError` before enumeration; there is
no sampled success. Missing local bindings may raise `KeyError`. Treat any
exception as no assessment. Limits apply to the evaluator; retain ordinary
SDK safeguards for opening and verifying untrusted catalogs.

### Assess recovery across replicated tiers

`ozma_sdk.ozmapack_recovery_tiers.assess_tiers(selection, now=now, confirm=confirm)`
models complete replicas of an approved manifest, a catalog and each required
payload component. It performs no reads or repair. Supply the entire history
in `Selection.payload`, including components needed only by earlier revisions.
Each `Owner.payload` lists the subset needed for its pin. Include any external
branches as well as leaves. A current pin can remain readable after a loss
that makes the complete history unavailable.

Use unique component, copy and owner labels within their respective sets.
Declare every shared dependency on each affected copy. A loss removes a
copy if any of its domains fails. A surviving supported copy suffices for
that component. Otherwise incomplete evidence takes precedence over denial,
then unavailability. A denial concerns one route; represent a global denial
on every route. The first unsupported tier determines the result, starting
with the manifest, then the catalog, then the required payload. For payload
gaps the same incomplete, denied, unavailable ordering applies. Retain the
original evidence alongside `Case.gaps` to distinguish causes.

`confirm(stage, selection, now)` must return literal `True` at both `start`
and `release` after independently checking the immutable selection, current
approval, observation interval, epoch, copy states, complete dependencies
and exact historical bindings. The external approval itself must remain
available. Identity labels cannot establish physical independence. Use
bounded, non-reentrant callbacks. Missing evidence can yield an incomplete
report; malformed or oversized inputs raise. Failed confirmation raises
`PermissionError`. Never use a partial result.

The evaluator accepts 1–16 owners, 1–32 payload components, 1–8 copies per
component and 1–8 domains per copy, with at most 16 distinct domains. Each
owner declares a depth of 0–3 and up to 16 named simultaneous losses of
1–8 domains each. The union of requested scenarios including no loss must
fit 512 cases. `depth_owners` and `named_owners` identify applicable owner
indexes in each case. A complete report means the evaluation finished;
inspect `history` and `pins` for support. This model excludes coded pieces,
quorums and recovery costs. Its authority is `none`.

See [Storage IR](profiles/storage-ir.md) for scoped claims and cache
dependencies, [object storage](profiles/object-storage.md) for preservation,
access and incomplete coverage, and [infrastructure](profiles/infrastructure.md)
for incarnations and the distinction between intent and observation.
