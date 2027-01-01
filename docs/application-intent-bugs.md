# Application intent SDK bugs

## INFERENCE-WEB-001 — Local model dispatch in browsers and workers — fixed for two profiles

**Outcome:** An offline host can request an embedding or a positional label
score vector using Ozma Inference. Previously a browser host had to initialize
ONNX Runtime and serialize its own calls outside the SDK. The graph-only v1
contract deliberately has a zero-call limit.

**Reproduction and resolution:** Bind a local model, prepare it, then request
two simultaneous vectors from a page or worker. `@ozma/sdk/inference-web`
now loads once, serializes runs and returns a correlated receipt. Unsupported
demands fail before dispatch. Closing rejects queued requests and withholds
late results. See [the provider contract and tests](inference-web.md).

## INTENT-008 — Return to the preceding retained visit — open

**Outcome:** In a media catalog or file browser, each Back action returns
to the visit immediately preceding the active one. The same item can be
reached through different parents. This applies across headless, browser
and standalone hosts. INTENT-007 covers reading position after a return.

**Contract gap:** Application and Interaction /1 support local assignments.
InterfaceIntent /1 draft-1 lacks a shared rule for verifying the active
visit against its retained predecessor in the same viewer and instance.
A fixed destination cannot capture the path taken at runtime.

**Reproduce:** Declare a local array slot `frames` in Application /1.
Starting at `[root, parent, child]`, validate three Interaction /1 `local`
assignments to that slot: `[root, parent]`, `[root]` and the original array.
All three shapes pass. A `back` event kind is unsupported. In the I1
reference evaluator, an active mandatory rule with the unknown predicate
`immediate-parent` prevents admission. This is a diagnostic probe only.

**Expected:** Two fresh Back inputs activate `parent`, then `root`, with
one local update and one indication of the active visit per input. No
fetches, service calls, durable writes or playback starts. At this root,
Back is unavailable. Idle and interruption before commit leave the path
unchanged; interruption after commit must never repeat the action.

**Risk and safe behavior:** An assignment can skip a visit or keep the
wrong parent active. Withhold a mandatory return and report the missing
capability. Never derive ancestry from labels, positions or stale IDs.

**Closure:** Exercise the same admitted package headlessly, in a browser
and on a standalone host. Reach one child via two identically labelled
parents, revisit an entity and change selection without adding a visit.
Verify the active visit and zero external effects. Refuse replay, stale
versions, missing parents, changed viewers and revoked access without
disclosing retained data. Test keyboard and small surfaces, interruption
and remount. Vary only the intent and repeat with a second application.

## INTENT-007 — Restore a collection's reading position on return — open

**Outcome:** after inspecting a detail, a user returns to the same place in
the retained collection. This applies to paginated search results and other
collections on browser and standalone hosts. Without input, nothing moves.

**Contract gap:** Application IR /1 can store local state, and InterfaceIntent
can identify scoped entities and bind input to a generation. The draft-1
[predicate vocabulary](../conformance/golden/interface-predicate-v1.json)
cannot require or verify a return position. No restoration record binds the
collection instance, viewer and query lifetimes, retained result set, scoped
leading item or header, and clipped offset with units to host evidence of
feasibility and actual placement.

Widget import reports `structure-only` for collections. In the separate
[read-only models](interface-intent-plan.md#explicit-read-only-models), table
rows lack keys. PyQt5 read-only trees and GTK4 trees rendered with
`gtk_tree_ids=True` retain validated model-local node IDs as metadata.
Those IDs alone establish neither collection scope nor a return position.

**Reproduction:** clip 16 of row A's 64 pixels, select B, open B and return.
Repeat at 48 pixels. For the first case, reorder A and double its height:
expect 32 pixels clipped. Then try a quarter of a 31-pixel row and a target
beyond the scroll limit. At scale one, Chromium rounded 7.75 to 8 and clamped
the latter. Qt table and tree defaults scrolled by item; pixel scrolling had
integer bounds and steps. These geometry probes used fixture identities and
did not demonstrate SDK admission.

**Native tree evidence:** at scale one, clip 6 of 24 pixels from the second
of two equally labelled siblings and select a third row. With the owner
retaining the result set, remount, swap the siblings and double the target's
height. Both Qt 5.15.13 (pixel mode) and GTK 4.14.5 (IDs enabled) restored
the same node at 12/48. With an explicit lifetime reset, both refused the
old action without scrolling. Collapsing the GTK parent left the ID in the
model but prevented visible placement.

In separate runs, grow the parent after placing the 6/24 target. With a
40-pixel first child, GTK adjusted scroll from 70 to 76 as the parent grew
from 24 to 30 pixels, preserving 6/24. With a 16-pixel first child, Qt stayed
at 30 as the parent grew from 8 to 27 pixels, exposing a different node.
Resizing the target itself on a later GTK event changed an immediate 6/24
to 6/31 after layout.

The owner must bind the model to the authorized collection, distinguish a
retained result set from a new viewer or query, and retire obsolete input.
The host must verify the visible ID and clipping after layout settles.

**Expected behavior:** on valid Back, restore the visible item and relative
position with the retained rows and continuation. Restoration itself causes
zero fetches, invocations or writes. Reject retired actions without navigation
or effects. After interruption, loss of access or replacement of the result
set, never apply a stale position. Report unsupported mandatory restoration
before activation until the host can demonstrate it.

**Closure evidence:** exercise the same admitted package headlessly, in a
browser and on a standalone host. Vary only the declared obligation. Observe
visible position separately from focus and selection. Cover a header,
duplicate labels, reorder, a missing row, pagination, repeated queries and
reopening the same viewer scope. Check unsupported hosts and demonstrate a
second application without renderer changes. Require zero visible scroll
on known infeasibility or invalidation before commit. Verify placement after
layout; report a mismatch without assuming rollback.

## AUTH-ROLE-001 — Role handoff loses independent-review history — open

**Outcome:** a worker may temporarily assume an eligible role. Its checker
must be a different authenticated agent, including after restart or release.
Without a current lease, no effect should start. Interrupted operations need
reconciliation before any retry.

**Reproduction:** give an agent an exclusive resource lease for writing,
release it, then request another lease as the reviewer of the same work.
Resource exclusion alone does not remember who held the conflicting role.
Ozagia and other SDK consumers need a shared role contract. Until supported,
withhold the checking operation. Require tests for both claim orders,
contention, expiry, policy rotation, lost replies and stale effect fencing.

The [local candidate](../spec/prose/core/role-lease.md) adds a transactional
Python reference and two policy profiles in `test_delta_role_lease.py`.
Keep this gap open until consumer migration and enforcement are qualified.

## GRAPH-001 — Shared graph workload contract has no qualified presentation consumer — open (validator partial)

**Outcome:** users of graph observations should be able to distinguish running,
queued and total attempts for each currently visible graph identity; doing
nothing must remain read-only, interruption must not make stale counts appear
current, and malformed or unsupported observations must be withheld with zero
effects.

The new experimental `ozma.graph-workload/v1` envelope and reference validator
define count semantics and bind source, aperture, scope, generation and revision
to independently provided context. The candidate contract is in
`conformance/candidates/graph-workload-v1.schema.json`; positive and negative
interop vectors are in `conformance/golden/graph-workload-v1-{positive,negative}.json`.
Neither a Studio TypeScript consumer nor an Ozagia producer is qualified by
these SDK files.

The schema is now registered as `org.ozma.graph-workload/1`; its explicit
`x-ozma-wire-discriminator` bridge preserves `ozma.graph-workload/v1`. Python
and TypeScript validators consume the shared vectors. This is validator/schema
evidence only, not a qualified presentation consumer.

**Remaining reproduction:** provide an envelope with valid counts, then change
the graph generation or remove an ID from the independently visible set. A
consumer that continues to show the old count has no generation-bound refresh
or visibility behavior. The SDK currently has no shared presentation binding
for loading, stale/unknown, failure, update cadence, partial graph visibility,
accessible count labels, or interruption/reconnect transitions. No app-specific
view may fill this gap.

**Expected state/effect count:** exact identity match admits the observation;
stale, hidden, duplicate or unsupported data is withheld; all paths perform
zero external effects. Close only with two distinct consumers exercising the
same vectors, generation/visibility invalidation and an observable accessible
presentation contract. Renderer/host qualification and update lifecycle remain
separate evidence.

## Inference model setup and selection — Python binding

Graph-only inference v1 forbids calls. Hosts previously repeated profile
validation and model selection. `ozma_sdk.inference_routing` resolves
identifiers without calling providers. No configuration means no named
route. Missing, conflicting or stale routes fail before any external effect.
Hosts supply trusted configuration, check admission and cancellation and own
transport and credentials. This is a Python API, not a service grant.

`profiles(bytes)` accepts `org.ozma.inference-profiles/1` with `profiles`
containing `id`, `label`, `model` rows. A null model delegates to host defaults.
`setup(default=..., roles=..., routes=...)` produces a revision-bound
`org.ozma.inference-routes/1` snapshot. `resolve(snapshot, role, revision=...,
route=..., available=...)` validates pins and optional model inventory. Roles
are planner, reviewer and worker. A named route cannot override a role pin.
See `conformance/suites/python/test_inference_routing.py`.

## INTENT-006 — Remote provider discovery and change subscriptions — partially resolved

Workspace `countPolicy` resolves bounded local providers and supports a separate
operator-run measurement process. `notifyOnSave` signals same-origin tabs.
`watchReadings: prefer-owner` adds bounded cursor-based long polling between
clients using native delivery. `test_peer_watch` covers two delivery processes
sharing a local host database, including Python writers, worker publications,
unrelated changes and direct grant withdrawal. `test_document_composition.py` and
`check_delivery_intent.py` cover the worker, read budget, stale results,
revocation, capacity fallback and independent browser contexts on separate
origins. `WorkspacePeer` discovers a single operator-selected owner's offers
and reads one binding across independent databases with matching packages.
`test_independent_workspace_peer` covers cancellation, budgets, authority and
conditional reads. `test_delegated_peer` covers expiring credentials limited
to one binding, grant withdrawal and explicit revocation on both owners.
`test_routed_workspace` and `check_delivery_intent.py` cover an operator-selected
remote reading in Python delivery plans, Chromium, GTK/WebKit and GTK labels.
Rust and Python can each act as owner or consumer. The paired presentation
test runs a native consumer with two independent native owners for one target.
`test_independent_routes_on_one_target` checks mixed Python and Rust owners,
partial revocation and subsequent updates. `test_cross_package_measure` covers
explicitly mapped counts from a separately pinned workspace, mismatch rejection
and revocation. `test_cross_package_decimal` covers a typed approved budget
with exact decimal scale, currency, quarter, scope and current-version checks.
The owner declares approval; the SDK does not verify an approval process.
The same test covers `org.ozma.data.quantity/1` for versioned decimal quantities
from committed cells. `test_package_defined_energy` adds a meter total entirely
through a package declaration. `test_observation_publisher` checks scoped direct
ingestion, latest-only SQLite retention, replay rejection and cross-runtime
restart. `test_publisher_watch_and_expiry` covers native owner notifications.
`test_observation_history` and `test_remote_observation_mean` cover retained
sample counts, exact decimal statistics and delegated aggregate reads. Elapsed
windows enforce minimum counts and withhold truncated results; see
`test_window_retention_boundary`. Freezer Checks adds maximum sampling gaps
and counts out-of-range observations. Freezer Watch and
`test_sustained_conditions.py` cover sampled same-side excursions, while
`test_remote_condition_count` checks scoped boolean results across hosts.
Freezer Incidents and `test_incidents.py` cover durable incident state and
explicit acknowledgement for local publications. Freezer Maintenance and
`test_incident_response.py` cover one explicitly granted local maintenance
request per opening, with atomic rollback and bounded receipts. Freezer Queue
and `test_maintenance_queue.py` exercise bounded pending work across incident
eviction, lease fencing, delayed retry and explicit reconciliation.
`test_native_maintenance.py` checks Rust/Python lease and completion handoff,
independent owner isolation and expired attempt reconciliation.
`test_worker_access.py` covers named HTTP workers, revocation and claim
ownership across delivery hosts. `test_remote_maintenance.py` exercises the
native client against both hosts, including private state, dropped replies,
replay and uncertain-claim blocking. `test_worker_recovery.py` verifies
sequenced lease recovery and all three outcome receipts across both owners.
Legacy claims without a saved request identity require manual reconciliation.
Freezer Dispatch and `test_maintenance_dispatch.py` exercise versioned provider
selection, local receipts, scheduled reconciliation and revision-checked controls.
`test_native_dispatch.py` covers shared Python/Rust scheduling, ledger capacity,
provider acceptance followed by owner rollback, and descriptor mismatches.
`test_remote_dispatch.py` covers independent ledger credentials, interrupted
acceptance and cancellation, retained controls and console-format native fixtures.
Remote ledger cancellation prevents a future registration when it wins the race.
`test_provider_transfer.py` covers a planned source retirement, retry after
copy failure and exact-base OzmaPack evidence deltas. Provider Capacity uses
shared read-only quantity bindings. Trusted build-time recipes extend native
admission beyond the two compiled workspace profiles. Native verification covers
the workspace and four document records plus count and literal-text workspaces.
Arbitrary data-binding admission still
requires a trusted build. GTK authors and reviews private plans and issues
credentials. Rust and Python quorum providers support manual promotion with an
available etcd majority. A lease supervisor can promote a preconfigured successor.
Native and Python dispatch clients can follow configured sites for the same
installation. Cross-site hardware qualification remains open.
See the [GTK and Qt import plan](interface-intent-plan.md) for
snapshot translation, live synchronization and remaining toolkit gaps.
Document presenters previously inferred grid, presentation and shape commands
from toolkit controls. `org.ozma.document-operations/1` now binds those actions
to application tasks and subjects; see [suite measurements](suite-layouts.md).
The other editor-specific tools, such as slide theme changes and shape ordering,
still need semantic bindings and cross-host qualification.
Edition 2 covers bounded review, named text snapshots, selection formatting,
range aggregates, slide management and shape stacking. Remaining shared gaps
include live anchor remapping, attributed discussion, revision branching,
multi-range selection, cross-sheet references, Office XML file interchange
and independent native editing parity. See the [outcome matrix](suite-layouts.md).
Edition 3 shares range operations between browser and native adapters. Remaining
gaps include live anchored threads, independently verified attribution, arbitrary
multi-block formatting, tracked changes, multi-generation branching, automatic
transport and presence. Restricted ODF and direct-successor merging currently
operate on SDK widget models only.
The SDK now owns structured editor proposals, journaled autosave and pinned
document differences. Remaining gaps: multi-version offline convergence,
interactive style and tree restructuring commands, unrestricted native
container reconciliation and qualification with a real screen reader.
`test_native_provider.py` covers independent native hosting, binding continuity,
abrupt process restart and offline evidence replication. Direct-session lookup
requires a compatible console and a retained, independently confirmed turn.
Live Ozagia validation, interruption of accepted
external work and constrained ARM storage endurance remain open. Timer-driven
incidents, external dispatch, raw history queries and trends remain open.
Timed quantities enforce declared age and quality
at lookup, expire in open views and recover on refresh. Verified sensor provenance,
more than two remote bindings per target, remote wakeups through
the consumer and cross-package mappings for arbitrary values remain open.
The Python host retains periodic refresh.
Close when two independent hosts can discover qualified remote offers, verify
authority and cost, cancel subscriptions and resume from a scoped cursor after
interruption without disclosing a revoked source.

Use the [agent instructions and issue template](../AGENTS.md). These are local
SDK bug records. No external tracker ticket is implied.

### Selection and review follow-up — partial

Writer edition 4 carries UTF-16 selection bounds into the shared formatting
reducer. Canvas edition 4 binds a set of layer IDs for left-edge alignment.
Remaining shared work includes persistent selections across sessions, editing
at ambiguous block boundaries, a general set of shape transformations and
authenticated reviewer receipts in the browser. The private store review API
is separate from the browser's editable suggestion history. Connected store
replication needs a host scheduler and authenticated peer handles.

## INTENT-001 — Document admission depends on editor kinds — fixed for single document surfaces

`org.ozma.document/1` admits an application by role without registering its
name. `test_document_composition.py` checks Python and Rust grants, isolation
and revocation. `check_delivery_intent.py` uses Field Journal and Briefs in
Chromium, GTK/WebKit and native GTK collection controls. Selection has no
owner effects. Earlier editor kinds remain compatible.

## INTENT-005 — Multiple surfaces and provider-bound roles — partially resolved

`org.ozma.workspace/1` supports multiple independent document surfaces and
per-surface revocation. **Remaining reproduction:** request a rich-text
document and a linked semantic diagram in one source. Keep the diagram rejected
until the resolver can negotiate both roles, scope the diagram provider to the
right instance, and prove independent selection, grants and writes in both hosts.

## INTENT-002 — Save policy coverage and negotiation — open

Notes and Markdown now use `org.ozma.document-save/1` with the five Office
editors. `test_document_workspace.py` exercises custom timing and raw text.
**Remaining reproduction:** request a custom save policy on a Contacts or
Calendar record. Those surfaces still commit from explicit actions, and the
SDK lacks a general negotiated lifecycle profile. Close when a shared
schema and resolver cover all editable surfaces, unsupported requirements are
refused, and changing just the intent changes the write trace on both hosts.
One settled edit should produce one acknowledged write, with zero overwrites
after a conflict.

**Fixed subset — edits during autosave:** hold the first owner response,
edit again and release it immediately. The browser save driver used to send
the second generation on receipt, before `trigger.afterIdleMs` elapsed.
GTK retained the timer. The driver now leaves the newer generation dirty
until its own trigger or a declared flush. `test_autosave_does_not_flush_newer_edits_on_receipt`
checks collection and text payloads, two idle delays, checkpoint overlap and
departure. Expect one write before the second trigger and two after it.

## INTENT-003 — Native surface support is incomplete — open

**Reproduction:** mount Writer using `document_controls` without WebKit. The
collection controls work, but the native adapter cannot resolve rich-text editing
and formatting from intent alone. The desktop shell currently uses WebKit.
Report that limitation and withhold unsupported native actions. Close with
equivalent selection, formatting, undo and save traces on independent renderers,
including one owner write for a committed edit and none for selection.

## INTENT-002 follow-up — abrupt device restart and interrupted saves — Chromium candidate

With `org.ozma.document-save/1` device retention enabled, edit two documents,
wait for local acknowledgement and terminate the browser without unloading.
The IndexedDB drafts survived while the separate localStorage pointer could
disappear, leaving the offline shell unable to open them. An interrupted PUT
could also be replayed on reconnect after an owner commit, yielding a false
conflict. Store the pointer with its collection, retaining the legacy fallback
for unmigrated profiles. On offline recovery or an uncertain write, recheck the
plan and read owner state before retrying. An identical owner value needs no
write; a different newer value keeps the local conflict and stops. Only a
matching base can proceed to the version-checked PUT. See
`test_office_readback.py`. Device loss, storage eviction and simultaneous
writers on different devices remain outside this evidence.

## INTENT-002 follow-up — replacing a conflicted collection — Chromium candidate

In Writer, make offline edits to Alpha and Beta, advance the owner version,
reconnect and choose discard with Beta selected. Previously the shared editor
removed the whole device copy before fetching its replacement. A denied read
lost both drafts and the recovery pointer. Review all document names before
confirming. Cancel or download without writing. Check the owner and render the
replacement before swapping any opted-in checkpoint; changes from another tab
must abort that swap. A failed read leaves the old view and export available.
Successful discard keeps device retention enabled; removing a device copy
remains a separate decision. Discard never writes owner state. See
`test_office_readback.py` and the explicit removal in `check_office_recovery.py`.

**Restart regression:** a v1 draft can conflict with observed owner v2. After
offline restart, two matching replies from v1 used to replace the drafts.
Keep `observedVersion` with the opted-in collection, separate from the draft's
`version` precondition. Reject regressing reads and clean replacements even
when a peer recorded a newer observation. Keep the original drafts, conflict,
download and cancellation available. Only fresh verified owner state can
replace them. Legacy rows without the field can establish only their saved
base until the next owner observation. Removing the copy clears both versions.

## INTENT-004 — Reauthentication on offline-shell restart — fixed in Chromium

**Reproduction:** enable device storage, reload offline, close the persistent
Chromium profile and reopen `/login` with Playwright `http_credentials`. The
navigation previously returned 401 on restart. `sw.js` now hands the challenge
back to browser navigation once. `tools/check_office_recovery.py` verifies
that Bob sees an empty collection, Alice recovers her own draft, and an owner
conflict preserves both versions. No Authorization header is injected by the
test. The opted-in browser profile is still a shared offline trust boundary;
this check covers online application behavior, not local disk isolation.
