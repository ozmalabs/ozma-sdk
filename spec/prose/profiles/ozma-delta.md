# OzmaDelta — change management across OzmaFS and OzmaDS

**Git is version control for a particular representation of information. OzmaDelta is infrastructure for change itself.**

A change can concern meaning, representation, location, policy or participation. Identify the resource and the intended effect independently of how a provider records it. For example, accepting one amendment may update a document, a search index and a Git projection. Those writes are effects of one decision. Moving a replica can leave every document byte unchanged. A participant joining an editing session need not create any persistent version at all.

## A change is a resource

Changes to changes are ordinary changes. The draft [`org.ozma.change-resource/1`](../../schemas/core/change-resource-draft-1.schema.json) describes the reference of a ledger record. `(scope, id)` identifies the evolving resource. A ledger point identifies an immutable version. A request describes a desired outcome and names a contract. A proposal pins a target version, a governing policy version and a replacement value. Its own editable value contains `title` and `desired`. This makes a proposed replacement, including a proposed policy or plan amendment, addressable by the same protocol. No special amendment level is needed.

Only a trusted host may establish genesis. Proposal submission is a separate permission. The authority owns identity, kind, ancestry, actors, ballots and lifecycle fields. A proposed replacement cannot edit those fields. Review checks current points along the full target chain, checks the authoritative policy, excludes contributors and rechecks prior voters' access at quorum. A policy change is decided by the existing policy. A single rejection closes the proposal. Quorum commits the decision and the new version of its immediate target in one transaction. Amending an open proposal clears its current votes and preserves older ballots in history. Review of the amended proposal is a separate decision. Stale proposals remain historical records and cannot be applied; resubmit against the new point. A schema validates one record. Authority checks enforce transitions and cross-record invariants.

A project is a versioned meta-change of requested outcomes. Its value contains a plan and an exact member point per node. Membership may include another project. Finish-to-start edges are independent of containment. Both must remain acyclic. A baseline can be submitted for separate PR-style review using `Projects.rollup`. Project satisfaction requires an assigned realization, completed prerequisites and verified evidence for the pinned request and baseline. An approved plan or successful dispatch alone cannot establish an outcome. Continuous monitoring belongs to separate obligations, preserving the historical completion fact.

See the [project guide](../../../examples/projects/README.md) and [comparison of systems and processes](../../../docs/ozmadelta-project-research.md).

## Cross-authority dependencies and evidence

Keep source-local history points and cross-authority dependency points distinct. A ledger entry identifies its scope, kind, reference and ordered prerequisites. Preserve native change and result identities when projecting ChangeIR. A declared edge can express a prerequisite or a decision's downstream effect. Neither chronological adjacency nor reachability alone establishes that an action caused a physical outcome. Keep graph links stable across replay. Permission to follow a reference must be checked separately from permission to read a record.

The [operations example](../../../examples/infrastructure/README.md#external-observations-and-repair) links a runbook requirement to an external observation, protected execution and signed recovery observation. Observation, verification and authentication of evidence are separate claims. Missing or stale evidence cannot authorize repair. Keep unresolved deadlines visible even while evidence is unavailable. A lease permits one current holder; every external target must enforce fencing to exclude delayed actions from a previous holder.

### Meta-changes: pull requests, merge requests and rollups

A **meta-change** is a change whose subject is a group of changes. A pull request, a merge request, a document review bundle and a cross-authority release are examples. Meta-changes have stable identities `(scope, id)` and immutable proposal revisions. The draft [`org.ozma.meta-change/1`](../../schemas/core/meta-change-draft-1.schema.json) describes the `ref` of a ledger record with that kind. The surrounding event supplies scope, point and causal parents. A host can use a qualified provider identifier such as `github:owner/repository/pull/42` for `id`.

An open revision lists ordered member points. A member may be a source change, another proposal revision, or its approval. The proposal's parents include the previous head, if any, and the member points. Membership is explicit: a predecessor or an ancestor of a member is not implicitly a member. Nested references pin exact revisions. Changing a child leaves an existing rollup unchanged. To include an amendment, submit a new parent revision against its current head and obtain a fresh review. Reject logical cycles, repeated direct members and conflicting versions of one nested group. Preserve overlapping paths and count a shared leaf once in first encounter order.

An independent principal approves or rejects the current open revision. The approval references that proposal and does not change child review states, bypass provider admission or authorize external execution by itself. The host decides whether nested approvals are required. Recording `applied` requires the current approval and exactly one evidence mapping per unique leaf. Each evidence point must descend from that approval and pass the host's `(approval, leaf, evidence)` verification policy. A combined observation may cover several leaves if verified for each. Partial effects remain separate ledger facts until coverage is complete. An applied group is closed; reversal requires another change.

`MetaChanges` commits the new ledger record and head comparison together. Its local authority tables distinguish registered proposals from arbitrary records of the same kind. Signed replicas can inspect the event history but do not acquire authority to review it. Restrict access to titles, principals, members, evidence and hidden dependencies. The [runnable rollup](../../../examples/coauthor/meta_change.py) uses a simulated verifier; production hosts authenticate actors and verify provider-specific observations independently.

### Signed events and filtered subscriptions

The draft [`org.ozma.delta-event/1`](../../schemas/core/delta-event-draft-1.schema.json) carries a ledger record, signer key identifier and Base64 Ed25519 signature. The reference point is lowercase SHA-256 hex of UTF-8 compact sorted-key JSON `[scope,kind,ref,parents]` with non-ASCII characters emitted literally. The existing record attestation signs `org.ozma.delta.attestation/1` followed by a zero byte and compact sorted-key JSON of the record using ASCII escapes. Both encodings follow Python `json.dumps` with separators `(',', ':')` and non-finite numbers prohibited. Use interoperable strings and integers in references; cross-language numeric canonicalization remains draft. The signer identifier selects an independently trusted verification key. Validate both the point and signature; schema validation alone establishes neither.

For [replication](../../../examples/infrastructure/services.md#signed-pull-replication), grant a fixed set of scopes including the necessary prerequisites. Do not expose hidden point IDs through cursors or parent references. A transport must bind the page to the stream and expected cursor. Commit verified records and progress atomically. A replica preserves claims and their ordering; it inherits no permission to execute the changes.

### Portable workflow bindings

[`org.ozma.delta-workflow/1`](../../schemas/core/delta-workflow-draft-1.schema.json) binds a run name to a dependency graph. Each node names its target scope and host-registered forward and compensation operations. Resolve every prerequisite within the recipe; reject cycles and duplicate parents. In the Python reference, `delta_recipe.validate` returns the SHA-256 hex digest of sorted-key compact UTF-8 JSON with literal Unicode. Preserve parent list order. Rebinding a run to another digest is refused.

`Dispatch(path, recipe, leases, owner=..., ttl_ns=...)` uses the durable local workflow coordinator. Pass `run` or `compensate` a map from operation ID to `handler(scope, lease)`. The handler must enforce the target's fencing token, authorization, artifact identity and preconditions at mutation time. Pre/post lease checks alone cannot exclude a delayed effect. Return `True` for verified success or `False` for a known failure without remaining effects. A lost lease or exception leaves an uncertain node. Independently verify external outcomes, establish that the previous worker stopped, then use `reconcile` before continuing. A workflow digest does not authenticate a handler or grant permission to execute it. Workers share local run storage; a consensus lease authority does not replicate this database.

### Replicated workflow recovery

For a small workflow, `Takeover(recipe, etcd_leases, owner=..., ttl_ns=...)` coordinates workers through one etcd cluster. Use a common lease prefix and globally unique run names. Restrict writes to the journal and lease prefixes to trusted coordinators. `status()` returns node states and audit entries. `run(handlers)` follows the same operation binding convention as `Dispatch`. The workflow lease reserves `workflow:<run>`. The journal persists after lease expiry. Each node transition compares the journal revision and the workflow and target lease identities in one transaction.

`Takeover.run` renews workflow and target grants in background threads. Choose a TTL with margin for network delays. The handler receives a snapshot of the grant: its original local expiry does not advance. Enforce the fence at the provider when writing. Renewal cannot stop a callback already in progress. A timeout can leave an effect in `running` or `compensating`. Stop the previous worker and verify the provider result before calling `reconcile(name, success, evidence=reference)` as an authorized operator. Success refers to the interrupted operation. Resume with `run` or `run(undo_handlers, compensate=True)`. Compensation closes forward execution before acquiring the first target. Failed compensations block their prerequisites and can be retried explicitly. Failed forward operations are terminal for that run.

Each transition commits a bounded state snapshot and a separate immutable audit entry in the same transaction. Previously embedded audit entries remain readable. Upgrade all controllers together. Limit each JSON object to 512 KiB and protect `/ozma/workflow-events/` alongside the journal. `status()` loads the entire audit history; use `journal.history(count, after=offset)` for incremental access to new entries. Plan for etcd storage growth.

`FencedConfig(leases, scope).observe()` returns the modification revision and configuration, initially `(0, None)`. `apply(expected_revision, config, lease)` compares that version and the target grant in the transaction that writes `/ozma/config/`, then reads back the result. Restrict writes to trusted controllers using the same lease prefix. The effect and workflow completion remain separate commits. Other providers must implement their own equivalent checks. No transaction spans etcd and an external provider. The local `Dispatch` database and replicated workflow store are separate; never execute the same job through both.

## Infrastructure execution and drift

An infrastructure declaration, a resolved plan, an authorized attempt, provider-reported completion and independently observed effects are distinct changes. One source revision can drive different plans and repeated attempts across targets. Preserve the environment, resource identities, plan identity, prior observations, executor outcome and observed effects. Report partial fulfillment and uncertainty explicitly. An observation can change without a deployment, including manual changes, controller reconciliation and failures.

The [infrastructure-apply/1 mapping](change-ir.md#infrastructure-apply1) records these distinctions. External side effects need their own authorization, concurrency controls and recovery. Reverting source history cannot undo them. Treat compensation as a new planned and verified operation.

## Coauthoring and Track Changes

OzmaDelta owns shared editing sessions, participant presence, proposed edits and review decisions. A document library, SharePoint adapter or editor maps its native resource, revision and locations into that shared model. Bind authorization to the resource and participant. Separate permissions to view presence, edit, review and publish. Expire heartbeats and drop session credentials on leave. Presence must not become part of retained document history by default.

A proposal identifies an author, base, target, expected content and replacement. Show pending proposals separately from accepted content. A resource may require tracking for every edit. Review records the reviewer and decision; acceptance and direct edits must respect the current authority's admission rules. Preserve independent proposals across edits by updating their locations. Surface overlaps and stale selections explicitly. Never silently accept a proposal against a different passage. Retain review information according to the document's access and retention policies, including removed text.

The [Python text example](../../../examples/coauthor/README.md) uses Unicode ranges. Rich documents need provider-specific anchors for paragraphs, cells, slides and formatting. A connector must declare coverage for presence, revision checks, review metadata and write-back. Do not infer those capabilities from file access alone.

Distinguish the revision of accepted content from the sequence of durable collaboration decisions. A reply can advance the latter alone. A bulk decision can apply several amendments together. Validate the combined result before exposing any of it. A discussion anchor follows independent edits; if its subject disappears or becomes ambiguous, keep the original quotation and mark the anchor detached. Apply document retention and access rules to quotations as well as revisions.

## Storage changes without a content edit

[Native synchronization and tiering](../../../examples/ozmafs/sync.md) use an explicit reconciliation plan. Copy, mirror, two-way synchronization and tier selection are OzmaDelta operations. A transfer adapter moves staged bytes; the coordinator owns conflicts, destination verification and the separate decision to remove a named copy. A successful tool exit alone cannot fulfill a relocation.

Treat “move” as a request. The [copy and pointer history](change-ir.md#storage-copies1) distinguishes selecting an existing copy, adding a replica, switching to a verified destination and retiring a specific source. A file can be served from cold storage while copies still exist on disk. The result of a request and the actual set of recorded copies must both be observable where authorized.

The [storage placement mapping](change-ir.md#storage-placement1) can record a file moving from hot disk to cold archive and back. A confirmed archive may change the retrieval method while the file's path, revision and exact bytes remain unchanged. A recall request does not make the file immediately readable. Keep the last confirmed placement and the pending request distinct. A new binding generation requires its own fidelity evidence; a tier change alone establishes neither loss nor preservation.

## Optional fidelity and lifecycle

OzmaDelta makes **no default losslessness guarantee**. A provider may start with a summary, retain a selected projection, or offer exact reconstruction for a limited period. Retention, completeness, authorization and present availability are independent. An immutable point can remain identifiable after its data has expired.

The optional [`org.ozma.delta-fidelity/1` companion](../../schemas/core/delta-fidelity-draft-1.schema.json) binds a declaration to one provider generation, scope, mapping, point, representation and boundary. The boundary identifies a versioned definition of what is covered, what is omitted and how equivalence is tested. Never transfer a claim from one representation to another. Use a separate schedule for the WAL bytes, a reconstructed database, and a logical query result. Keep these declarations outside immutable ChangeIR documents so policies can evolve without rewriting history.

| Level | Declared capability within the boundary |
|---|---|
| `exact` | Reproduce all specified bytes or native identities exactly, subject to the listed prerequisites. |
| `equivalent` | Recover the defined logical result; physical encoding may differ. |
| `partial` | Recover only the identified subset. No completeness claim for omitted content. |
| `summary` | Report metadata or aggregate evidence only. |
| `none` | Explicitly offer no reconstruction for this window. |

Windows use absolute Unix seconds, inclusive `from` and exclusive `until`. Order them without overlap. A null end means no scheduled end in this declaration. Missing declarations, gaps and expiry without a successor yield `unknown`. No level progression is mandatory. Reinstating an exact claim after compaction requires independent evidence of recovery. Consult the current admitted provider for supersession and revocation; this local schedule has no power to enforce either.

The [fixture](../../../conformance/golden/delta-fidelity-draft-1.json) starts at Unix epoch for testing. It declares exact SQLite checkpoint pages for seven days given the base and WAL, equivalent schema and row values through day 30 from a logical snapshot, then a summary through day 90. A missing base blocks exact reconstruction even on day one. A ZFS send stream can still be byte-exact when its origin snapshot is unavailable for receive.

`ozma_delta.delta_fidelity.declared_at(schedule, subject=subject, at=seconds, available=ids)` reports the declaration and missing prerequisites. This is policy evaluation only. Verify actual inputs, evidence and current authorization separately. A consumer requiring exact recovery must reject weaker or unknown levels and unmet prerequisites. Report an unmet active promise explicitly. Expiry does not erase independent copies, prove deletion, or change the integrity of a previously downloaded artifact. Apply the [data lifecycle rules](../core/security-and-data-lifecycle.md) to each copy and the declarations themselves.

## Working copies and native deltas

OzmaDelta also carries [physical storage changes](../../../examples/ozmafs/deltas.md): an OpenZFS incremental send or a SQLite write-ahead log. These mappings preserve native bytes and explicit prerequisites. They do not turn storage operations into application-level edit proposals.

OzmaDelta is the shared capability for proposing, combining, validating and publishing changes to resources exposed through [OzmaFS](ozmafs.md) and [OzmaDS](ozmads.md). Each domain defines which edits are meaningful, which invariants must hold and which state remains private.

The [Python SDK](../../../python/ozma_sdk/ozma_delta.py) exposes `View`, `Sessions`, `Authority` and `SnapshotStore`. A session starts at a retained generation. Its views translate local edits into proposals. Preview evaluates the selected proposals together. Conditional publication checks that the reviewed candidate and the authority's generation still match.

[ChangeIR](change-ir.md) is OzmaDelta's portable history representation. Its draft identifier remains `org.ozma.change-ir/1`. A working copy or unpublished proposal does not automatically have a ChangeIR mapping. Existing Python modules and saved histories remain compatible.

See the [JSON and INI settings example](../../../examples/ozmafs/sessions.md) and the [files, Git and SQLite inventory](../../../examples/inventory/README.md). The current coordinator operates locally. Live cross-session notifications and distributed publication remain [research directions](../../../docs/change-ir-research.md).
