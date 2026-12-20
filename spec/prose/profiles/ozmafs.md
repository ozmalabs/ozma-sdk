# OzmaFS: versioned items and native storage graphs (draft)

OzmaFS connects storage providers through scoped identity, pinned references,
observable consistency, and lifecycle evidence. It is not a common disk format.
The [object storage profile](object-storage.md) governs views and indexing;
[Control](../core/control.md) governs access, including evaluation of predicates
and graph edges. The [data lifecycle](../core/security-and-data-lifecycle.md)
profile governs retained copies and claims of erasure.

[Storage IR](storage-ir.md) describes the resources and backing relationships
used by those operations, including Git, Ceph, S3, ZFS, Btrfs, LVM and XFS.
The [storage graph](storage-graph.md) is the shared logical layer for file,
database, object and native graph projections over arbitrary providers.
[HTTP resources](http-resources.md) use the same graph and open model, whether
the URL names a public page or an authenticated shared document.

[ChangeIR](change-ir.md) is shared with OzmaDS. It distinguishes changes to
items from changes to entries, references and views. For example, renaming
an entry can leave its target revision unchanged. A mount and a record view
can expose one underlying change when their provider establishes that link.
The file interface retains its own open, write and durability rules.

## Git and SQLite projections

OzmaFS can present the same pinned entries as ordinary files, a bare Git
repository or a standalone SQLite database. The backing provider and the
client format are independent choices. [Reference projections](../../../examples/ozmafs/README.md)
produce ordinary files that can themselves be served by FUSE. A generated Git
snapshot has synthetic ancestry; preserving native history requires a qualified
mapping such as [ChangeIR](change-ir.md). A generated SQLite image has a
declared relational schema and a fixed observation point per input. Neither
format implies writeback, push support or a shared transaction across providers.

## FUSE is an OzmaFS view

OzmaFS owns the filesystem projection: names, directory enumeration, handles,
range reads, mount lifetime, cache behavior and errors. FUSE is one OS-facing
adapter. It can compose any providers that satisfy the requested file semantics.
Providers may expose OzmaDS rows, object versions, code graph points, Git blobs,
stable computations or existing files in one namespace. ChangeIR is useful for
providers with retained history; a provider can serve a pinned file without it.

The [read-only Linux example](../../../examples/ozmafs/README.md) accepts an
explicit set of relative entries. Each binds a provider-local point, exact byte
length and a range reader valid for that point. No provider path is interpreted
as a mount name by default. Reject collisions. If the requested bytes cannot be
served, report an error rather than substitute a newer point or truncate silently.
Multiple entries do not imply one atomic snapshot. A live stream needs a defined
window or separately qualified streaming view before it can promise random reads.

Only expose data already authorized for the mount's lifetime and local caching.
The reference adapter cannot enforce revocation of already cached bytes. Writable
views, refresh, dynamic enumeration and remote lease management require separate
qualification. No write, execute or publication authority follows from mounting.

## First SDK contracts

[`org.ozma.storage-reference/1`](../../schemas/core/storage-reference-v1.schema.json)
is the common logical reference. Its tuple identifies an authority,
collection and item, then selects a moving head, immutable revision or live
source incarnation. Authority here is the logical identity namespace, not a
grant or provider generation. Map backend IDs explicitly: an item catalog
result inherits the collection and authority from its selected service; a
Git projection maps its repository/commit/native subject; a preview adds its
source selector and derivation provenance. Do not infer a mapping from a path,
URL, digest or display name. A service must describe the exact reference
schema revision when using it in a contract. Native IDs and binding/evidence
claims remain separate records.

- [Item store](../../contracts/item-store-draft-1.json): resolve a current item,
  read a pinned revision, publish a bounded inline record or byte value, and
  recover a commit receipt. Collections scope identities, authorization and
  atomicity. A revision is immutable; neither its byte digest nor a path is
  the item ID. Providers advertise an inline size limit and qualified crash
  model before clients select them.
- [Git graph](../../contracts/git-graph-draft-1.json): resolve refs, read native
  objects, test inclusive ancestry, compute all merge bases, and separately
  advertise guarded branch advancement where recoverable. Availability and
  authority are evaluated in the selected repository. A service may expose
  the graph without exposing a mounted tree or any mutation.
- [Item catalog](../../contracts/item-catalog-draft-1.json): snapshot listing
  and an exact media-type filter, with pinned hits and explicit coverage.
- [Storage open](../../contracts/storage-open-draft-1.json): pinned or
  following read, initial revision and observation position, resume/gap,
  bounded inline byte reads and close. The observation position is part of
  open; an editor does not register a second watch. This slice uses discrete
  observations, with transport streaming, write and session modes separate.

### Item commit retry equality

Within the caller and collection receipt scope, compare `item`,
`expectedRevision`, `mediaType` and `encoding` exactly, with no string or
media-type normalization. For `base64`, decode strictly as padded RFC 4648
Base64 before comparing exact byte sequences; require zero pad bits and
reject malformed input before recording a receipt. For `json`, compare canonical UTF-8 bytes as defined by
[RFC 8785](https://www.rfc-editor.org/rfc/rfc8785). JSON object member order
and whitespace are immaterial; array order, string code points and canonical
number values are significant. The JSON binding must reject duplicate member
names, invalid Unicode and values outside the supported JCS input model at
the decoding boundary, before accepting a request. Reject integer-valued
numbers outside ±9007199254740991 using the input value before binary64
rounding. Also reject decimal inputs whose exact mathematical value differs
from that of the RFC 8785 canonical number spelling, for example
`0.10000000000000001` canonicalized as `0.1`. Compare decimal values before
binary64 conversion; equivalent spellings such as `1`, `1.0`, and `1e0`
remain equivalent. Use strings for larger integers or precision beyond the
canonical number representation.
`readRevision` returns the canonical JSON value; original JSON wire spelling
is not part of this representation. For non-JSON
bindings, accept only values that have the same JCS interpretation. Compare
the normalized content or a digest of its unambiguous encoding; do not hash
the raw wire envelope. Identical content under another encoding is a different
request. Authorize before reading or returning any receipt.

Record successful commits and terminal `stale_revision` or `quota`
rejections. The same request ID replays the original disposition even if the
head or available quota has changed; `lookupReceipt` returns the same
disposition. A caller that wants to try again after a confirmed rejection
uses a new request ID. A pre-acceptance denial or validation failure does not
create a receipt. If the provider cannot determine whether it recorded an
outcome, return `outcome_uncertain` rather than starting a fresh write.

## Git is a native graph

A commit has an ordered parent list and a root tree. Tree edges carry native
path bytes and modes. A blob holds bytes; an annotated tag is an object with
its own target and metadata; a ref is a mutable name. A gitlink names a commit
in another repository and grants no access to that repository. A Git LFS
pointer is a blob; its payload is separately authorized, verified and reported
unavailable if missing. Verify native IDs with Git's type/length framing and
the repository's hash algorithm. Never reinterpret a Git ID as an Ozma item
ID. A commit maps to a collection snapshot; a tree entry is a view at that
snapshot. Continuity of an item across a rename requires an explicit domain ID
or a versioned mapping.

Keep source history distinct from derived domain graphs. A projection records
repository, commit, source path and object ID, plus the semantics/validator
revision used. Approval, admission, artifacts and observed deployments link to
that projection as separate records. A valid signature authenticates a Git
object under a key; authorization, admission, and whether that key is trusted
for a purpose belong to Control. A textually clean merge can still produce an
invalid graph, such as two workloads claiming exclusive access to one volume.

Honor shallow boundaries, missing objects and disclosure limits when answering
graph queries. Use the actual Git parent graph, without replacement objects or
grafts. A visible ref or commit ID is not a grant to every reachable object.
Expose exact native objects only when their entire contents can be disclosed;
redacted semantic projections have their own identity and coverage. Pin reads
by object ID after resolution; a moved ref is never a substitute for a missing
object. Pinning an ID does not guarantee retention.

## An open file is a lease on data

A directory entry is a durable reference; opening it acquires scoped,
time-bounded access. A pinned open keeps the resolved revision for the life
of its handle. A following open starts at the resolved revision and may
advance only within its admitted item or session.
For Git this can include the repository, commit and tree entry; the bytes may
be served by any currently authorized binding that preserves the requested
representation. A lease does not transfer ownership or promise a local copy.

Distinguish an **access lease** (permission to use data), a **residency lease**
(an admitted reservation to keep verified bytes at a named cache/tier), and
the source's **retention policy**. They can expire independently. Access
revocation denies new I/O, with in-flight read and open-handle behavior governed
by the binding contract. Expiring a residency lease releases its reservation;
it does not erase bytes, remove a reference or revoke another consumer's lease.
Renewal rechecks current policy and does not silently retarget the revision.

The SDK should expose independently negotiated operations:

| Operation | Observable behavior |
|---|---|
| Notify intent | Declare expected revisions or ranges, purpose, likely access time, priority and expiry. A hint grants no read, fetch, wake-up or residency authority. Report whether it was accepted, coalesced or declined. |
| Prefetch / warm | Explicitly request background materialization of authorized data at an allowed tier. Return a cancellable request handle; inspect queued, fetching, verified ready, partial, unavailable, cancelled or expired state. Report verified ranges and their observation time. Completion alone is not a residency guarantee. |
| Readahead | A bounded speculative range policy on an active read lease. Honor byte, I/O and network budgets, apply backpressure, and cancel obsolete work on seek, release or expiry. A foreground read has its own outcome. |
| Acquire / renew / release | Bind the handle to caller, revision, allowed operations and expiry. Optionally admit a separate residency lease with a quota and scope. Report policy limits and whether offline reads are authorized. |
| Remove cached data | Release a caller's reservation or request eviction in an authorized cache scope. Report blocked by another reservation, deferred, evicted, or unknown. Distinguish logical unavailability from verified physical erasure. Never delete the authoritative copy as a side effect. |

Cache keys preserve scoped authority and representation identity even where
the provider deduplicates verified bytes. Report cache residency separately
from authorization, source reachability and backup durability. Do not disclose
another caller's use via cache status or intent notifications. Use bounded
TTL and eviction policies, and account for ongoing reservations, in-flight
fetches and shared bytes. Intent, prefetch and residency operations must stay
within current grants and policy; listing or search alone triggers none of them.

## Multiple opens and collaboration

Several callers can open the same item with different semantics. A pinned
reader can keep reading revision A while a writer publishes B and collaborators
edit a live document. A live open binds to a named head or collaboration
session; it has an explicit starting revision and a policy for following
changes. A pinned open never silently becomes live. Each handle has its own
principal, grant, expiry, view and requested behavior. The provider reports
what it admitted, or rejects an incompatible combination without silently
changing existing handles.

### Open handles are live graph relationships

Opening a resource creates an authorized relationship from the app instance
to the item, via a handle bound to a revision, followed head or session.
The opening operation establishes this relationship and its observation
boundary together. For the native editor, a document open includes change
delivery through that relationship; the editor does not register a separate
filesystem watch or poll a path. Return the initial revision or session
state and a resume position from the same logical boundary. A concurrent
publication must appear in that initial state or in the subsequent stream;
if neither can be guaranteed, report a gap and require resynchronization.

Deliver authorized, scoped changes appropriate to the open: head advances,
session updates, and changes to the selected entry or to the handle itself.
A pinned read continues to return its pinned bytes even when the handle
reports a newer head. Rename, unlink, and replacement at the same path are
distinct: an open item does not silently become a different item. A clean
editor buffer may reload on a head change under its follow policy; a dirty
buffer retains local edits and enters its conflict or collaboration flow.
Authorization is reevaluated on delivery and resume. If access is revoked,
notify only the affected handle of its termination without disclosing the
newly protected state.

The item-level `storage-open/draft-1` binding carries head advances only;
it is not an entry or collaboration stream. Do not advertise entry-change
coverage on this binding. An affected entry observation that cannot be
represented must terminate with `gap`, so callers cannot treat an invalid
position as caught up. Use a binding that carries distinct rename, unlink
and replacement events when those are required.

An idle open is cheap logical state: it need not retain a file descriptor,
pin cached bytes, allocate a watcher per handle, or hold a writer lock. A
provider can multiplex change delivery over one connection and fan out from
its authoritative commit or session feed. Bound queues and use an explicit
gap on overflow; coalescing may report a new head only where the contract
allows it and must never discard required edit operations silently. Release,
lease expiry or app teardown removes the live relationship. If a provider
cannot demonstrate integrated change coverage, advertise the limitation and
decline opens that require it. A provider may use a shared native event source
internally to observe externally mutable files, with its real gap and freshness
semantics; that is not an extra API the editor must assemble.

### Preserve the open relationship across provider changes

The broker's open handle names a logical relationship. Its provider-specific
attachment has a separate binding ID and generation. An admitted migration
may replace that attachment while preserving the handle, caller, item, pinned
revision or session, expiry, and promised observation and publication behavior.
This is a separately qualified capability. In-band recovery may be part of
the agreed contract; applications must not have to recreate their open or
collaboration session to complete the migration.

Capture a consistent cutover point with the state needed by existing opens:
pinned bytes and revision mappings, authoritative head and write/receipt
watermark, observation position, and collaboration state or a verified link to
its continuing authority. Preserve pending edits as required by the session
contract. Verify the destination and recheck grants and the approved
[Storage IR translation](storage-ir.md#translation-loss-and-cross-layer-features)
against the exact binding and dependency generations. Fence the old write
authority at the effect boundary before enabling the replacement. Switch the
logical attachment with a guarded generation change and reject late effects
from the old generation. Before cutover the source can continue only while it
still holds authority. After cutover, reversal requires a new handoff of the
current state. See [infrastructure migration](infrastructure.md#workload-and-storage-migration).

Resume observation from the logical checkpoint with the promised ordering,
deduplication and gap behavior. If required state cannot be preserved, decline
continuity rather than retargeting a pin, forcing a reopen, or weakening a live
session. Derived previews and index observations retain source-revision
provenance. Reuse them only while validation, authorization and advertised
coverage remain valid; rebuilding them does not change the logical item or
renew a grant.

### Admission modes and coordination

| Open mode | Contract |
|---|---|
| Pinned read | Read one exact revision. May coexist with later publications when the provider can still serve the pinned bytes. |
| Follow | Observe an authorized head or session, with ordering, gaps and resync behavior declared. Each read identifies the revision or session version served. |
| Exclusive write | The provider enforces one admitted writer at the relevant resource boundary, with explicit compatibility with readers, expiry and fencing. |
| Optimistic edit | Several callers edit from named base revisions; publication compares the expected head. Competing publications can conflict or create separate branches if that operation was explicitly admitted. |
| Collaborative edit | Participants join a scoped live session. Its protocol defines the edit model, visibility, ordering or causal rules, offline/rejoin behavior, acknowledgement and durability, and how work becomes an immutable revision. A shared writable handle alone does not provide these semantics. |

A provider declares its compatibility rules at the scope where it can enforce
them: item, document session, collection or backing resource. Requirements
such as stable reads, concurrent editing or open-handle revocation belong in
admission. For collaboration, separately declare **how peers communicate** and
**who decides** conflicts and publication:

- **Peer-negotiated:** authorized participants can discover one another and
  negotiate coordination directly over scoped authenticated channels. They may
  agree to take turns, keep separate branches, or exchange edit operations
  under an agreed convergence protocol. Presence disclosure and invitations
  need their own grants. Peer agreement affects only the session unless the
  storage authority can enforce it at publication.
- **Arbitrated:** a named service mediates admission, ordering, locks or
  conflict resolution, and can record decisions. It can relay edits or let
  peers exchange them directly. Declare its authority, failover and partition
  behavior; an unreachable arbitrator does not imply permission to bypass it.

Bind negotiation and edits to the session, resource, participant and current
policy or generation. Session membership permits only the agreed operations;
viewing a document grants neither presence visibility nor editorial authority.
Report provisional edits, peer or arbitrator acknowledgement, and durable
publication separately. Reject or explicitly retain conflicting edits as
branches; never silently overwrite them on reconnect. A collaboration
algorithm such as a CRDT or operational transformation is an advertised
document protocol, not a universal rule for arbitrary byte streams. Git can
provide branching, review and immutable checkpoints without claiming live
co-editing; an editor service can add co-editing and publish checkpoints to Git
or the item store under a separate grant.

## Contracts to add before v1 promotion

1. **Items and views:** staged and verified streaming/range I/O, with a
   collection-scoped transaction for revision/head/entry/edge mutations. An
   entry can pin a revision or follow its head. Unlinking is separate from
   retiring revisions and from confirmed erasure.
2. **Catalog:** exact typed filters and direct edge lookup, snapshot-bound
   pagination and a committed change feed; bind cursors to query and caller,
   communicate freshness/coverage, and require a rescan after invalidation.
3. **Git projections:** pinned tree reads and diffs, semantic diffs, and typed
   source/projection/provenance links. Use opaque bounded cursors for listing;
   preserve native details when round-tripping. Record raw history and domain
   validation separately. Qualification must exercise standard Git tooling.
4. **Recovery:** consistent checkpoint export, verification and restore evidence,
   with a watermark and failure-domain scope for each acknowledged copy.
5. **Access and materialization:** lease acquisition and expiry, bounded
   intent notification, prefetch status and cancellation, readahead and scoped
   cache removal. Qualify offline and in-flight behavior per binding.
6. **Concurrent opens:** explicit compatibility and contention outcomes,
   open-bound change delivery with an initial state and resume position,
   scoped peer/session discovery and coordination, and publication semantics.
   Qualify peer negotiation and arbitrated collaboration independently.
7. **Adjacent services:** bounded log read/tail/export with gaps and separate
   remote acknowledgements; storage capability and lease operations; writable
   attachments and failover only where the backend can demonstrate fencing.
   Databases and graph engines can remain independent consumers of a qualified
   volume or supply records and indexes under their own operation contracts.

The draft contracts specify payloads and outcomes. The shared reference and
open payloads are callable drafts; operational evidence and provider graph
schemas, transport implementations and durability qualification remain pending.

## Lifecycle authorities

| Transition | Owner and observable result |
|---|---|
| Open, close, expiry or revocation | The logical broker owns the relationship and its access status; each effect boundary reports enforcement for the handle generation. A revoked grant never resumes by replaying an old receipt. |
| Unlink or retire a revision | The authoritative store records the entry/head transition or retirement. Neither result attests erasure; independent references and retention holds may survive. |
| Cache eviction or projection/index invalidation | The derivative provider records unusable, removed, blocked or unknown within its scope. Preserve source provenance and report coverage separately from source availability. |
| Restore or erase | The recovery or lifecycle authority names the consistency point and authorized copies involved. Restoring bytes does not restore old grants or resurrect retired entries implicitly; report authorization and disclosure independently. Verified erasure covers only the demonstrated scope. |

Expose transition status with the relevant logical reference, owning binding
and generation, and observations where the caller can see them. Distinguish
authority withdrawal, renderer withdrawal, and physical erasure. A provider
that cannot establish an effect reports unknown rather than borrowing evidence
from another lifecycle boundary.
