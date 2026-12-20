# Draft profile: objects, storage views and indexed search

See [OzmaFS](ozmafs.md) for the first callable item and catalog contracts and
the native Git graph provider model.

A file is one view of an object. In this profile a scoped logical object can
have multiple revisions, references, representations and storage locations.
A filesystem path names an entry in a particular view. A reference can follow
the current revision or pin a particular one; its contract must say which.
Equal content hashes establish equality of the hashed bytes under the named
scheme, not common ownership, metadata, or logical identity. Unlinking one
entry removes that reference; it does not establish erasure of other entries,
replicas or retained revisions.

Metadata is open-ended. A claim identifies its subject (object, revision,
representation, view entry or relationship), property in its defining namespace, value and
source. A photo's capture time can belong to a revision, its filename to a
directory entry, and its album membership to a relationship. Keep competing
assertions and their provenance when no applicable rule resolves them. A tag
attached to a private album does not automatically become visible on every
other reference to the photo.

Record who asserted a claim separately from who can change it. A catalog
rescan can identify unchanged bytes without establishing continuity of the
catalog entry, annotations or album relationships. Mark unresolved bindings as
such; do not migrate permissions or private annotations based on byte equality.

## Optional admission contracts

A provider may require a versioned contract before publishing any mutation to
a resource. State the applicable model, claim, acceptable verification methods
and evidence requirements. The claim may quantify over every behavior of the
specified model. Neither a passing sample nor a verifier's method name implies
that coverage. The trusted verifier must establish the required property for
the actual candidate under the declared assumptions.

Enforce the contract at the authority across every admitted write interface,
including deletes and batches. Validate the complete proposed state, recheck
the rule and base at the commit boundary, and commit required evidence with
the accepted point. Missing verification, mismatched evidence, or a stale
base cannot authorize publication. Private drafts can remain incomplete.
See the [local implementation and exhaustive example](../../../examples/warehouse/README.md#contract-gated-writes).

## Visibility and S3 access

Declare consistency for each binding, operation and scope. A storage tier,
replica count, transfer receipt or file format does not decide visibility.
In the [local S3 subset](../../../examples/ozmafs/s3.md), a bucket selects:

- **Read-after-write:** after success, a later GET, HEAD or ListObjectsV2
  request from any client of the same authority observes the committed PUT,
  overwrite or deletion, or a subsequent change. Each list page has its own
  observation point. Concurrent requests can race.
- **Eventual:** a successful write commits at the authority while reads can
  still return the previous value or absence. Under quiescence and a progressing
  clock the reference view converges. A stale absence cannot authorize pruning.

Both modes evaluate write conditions against the latest committed state at
the authority. A client requiring read-after-write must reject an eventual
binding or use a separately qualified confirmation mechanism. Do not silently
downgrade after failover. Neither mode promises multi-object transactions,
visibility at another provider, or updates to existing pinned handles.

The [bucket projection](../../../examples/ozmafs/s3.md#view-the-same-bucket-through-ozmafs-sqlite-and-git)
separately declares live source consistency and pinned representation semantics.
Capture membership, revisions and bodies at one visibility cutoff. Identify
changes by object key within the authority and bucket, even if the projected
path changes. A visible comparison is not a journal or retirement instruction.

## Libraries, shares and reachability

A library is a named, scoped view with its own identity and a membership
definition: explicit entries, a saved query, or a composition of views. A
sublibrary selects within its parent. For example, `Home media / Family films`
can select one album from the household library. A recipient can mount the
share under a local alias. Traversal, search and caching are bounded by the
intersection of the share, parent scope and caller grants. Sharing a child
does not reveal its siblings or grant access to every copy of its content.

A share declares which catalog fields the recipient may retain, for how long,
and under what conditions offline disclosure remains authorized. A recipient
may choose to retain less, including nothing. Catalog retention and media-byte
caching are separate permissions. At search time report the catalog observation
time and coverage separately from fulfillment reachability. With a valid
offline grant and cached title, an unavailable origin can yield a historical
catalog hit. Mark an observed failed offer `unreachable` only for that caller,
path and observation interval. Do not promote one failed probe to a claim about
all offers. Without a
cached entry or another authorized source, return no such hit and incomplete
coverage. An expired offline grant cannot disclose a cached title. An absent
probe means `unknown`, not `unreachable`; an offline catalog does not make a
separately authorized local playback copy unavailable.

## Same work, different representations and delivery offers

An index can assert `representation of edition` and `edition of work` with a
source and scoped subject IDs. These are different relations from byte equality.
A licensed catalog identifier or curated match may establish that a 720p encode
and a 4K encode depict the same cut of a movie. Matching titles alone leave a
candidate match. At work grain show one movie with its authorized alternatives;
at representation grain retain each encode. A different cut, language track or
accessibility feature can matter to selection even when the work is the same.

Associate delivery offers with individual representations. Each offer describes
its provider and method, availability as observed and when, prerequisites for
activation, expected time to first usable bytes (estimate or bound), costs and
applicable grants. A dynamic cache may admit newly added or frequently watched
representations and evict them later; its policy is not evidence of residency.
Eviction withdraws that cache offer, not the edition or origin copy.

For example, a native streaming cache can serve 720p now, while an archive
provider can serve 4K via a different protocol after waking a bulk server in
an estimated 300 seconds. Advertise `ready` and `activatable` independently;
`starting` becomes `ready` only on fresh evidence. Listing or searching must
not initiate wake-up. A playback request allowing either resolution can select
the ready copy. A mandatory 4K request can seek authorized activation and
report the wait, or report no qualifying offer for its deadline. Neither
a five-minute estimate nor permission to search constitutes a startup guarantee
or authority to wake the server.

A caller may also request **start now, upgrade when ready**. In one playback
session, accept 720p initially and prepare the preferred 4K offer in parallel
if activation is authorized. Continue playing 720p during startup. At handoff,
recheck that the target is playable and authorized, maps to the same edition
and current presentation position (including any seek during startup), and
preserves required tracks. Switch at a decodable boundary within the caller's
interruption allowance; a seamless-only request has zero allowance. If the
upgrade fails, the timelines cannot be aligned, or the pause would exceed the
allowance, keep the current offer while it remains authorized and usable and
report the upgrade as unavailable or deferred. If both offers fail, report
interrupted playback; if the current grant expires, stop using that offer.
Bind preparation to the session and its current seek generation; a seek
invalidates a prepared position. Revalidate before committing a switch or
releasing the current stream. Ending the session cancels its pending handoff.

The [shared-library example](../../../conformance/golden/shared-media-library.json)
shows a parent, shared child, metadata-cache permission, edition identity and
two time-stamped delivery offers. The identifiers and methods illustrate one
provider's declarations, not a mandatory wire encoding.

## Searching by aperture

A caller specifies the objects, relationships, views and metadata distinctions
of interest, the grain of results (for example works, editions, representations,
objects, revisions or entries), and which
fields to return. Evaluate that request within the caller's [disclosure
aperture](../core/control.md#disclosure-apertures-and-grain). Authorize predicate
evaluation as well as projection: returning only public filenames still reveals
a private tag if the results were selected by that tag. Never silently drop an
unsupported or disallowed predicate and return broader matches.

An index is a provider of observations with declared coverage, supported
predicates and freshness. A graph-native relationship index, filesystem
catalog or external search engine may all contribute. Push a predicate to a
provider only if its semantics and disclosure scope permit it. A candidate
from a stale or approximate index needs verification before being reported
as an exact current match. Combine results at the requested grain using scoped
identity evidence. Preserve separately authorized matching references; do not
guess identity from a path, title or hash. Apply the same disclosure bounds
to counts, facets and explanations as to individual hits.

Report whether the authorized search scope was fully covered at the requested
freshness. A partial search with zero hits means *no verified hits in the
searched portion*. Any explanation of missing coverage must itself be
disclosable. Discovery of a match does not confer permission to read its bytes.

Keep the **query** (predicate, result grain and projection), **aperture**
(authorized evaluation and disclosure), and **coverage** (what was examined
at the requested freshness) distinct. For authorized evaluation use three
truth values. `NOT unknown` is unknown. For `AND`, false dominates and both
operands must be true for true; for `OR`, true dominates and both operands
must be false for false. Only true qualifies as a verified hit. Denied queries
must not consult protected providers or reveal their availability.

| Provider contribution for this query, scope and revision | Consumer rule |
|---|---|
| Exact and complete | Return verified hits; exhausting the result covers the declared scope. |
| Complete candidates | All matches are candidates; evaluate the remaining predicate before returning hits. Unknown candidates prevent a completeness claim. |
| Verified but incomplete | Return verified hits with incomplete coverage. Rechecking an approximate index's candidates cannot recover omitted matches. |
| Unsupported or unavailable | Seek other authorized evidence or report incomplete coverage. Neither condition proves absence. |

An empty candidate list establishes absence only if candidate enumeration was
complete for the requested scope and freshness. Verifying every returned row
does not establish that an unavailable index or a truncated page omitted none.

Bind a page cursor to the caller context, query, result grain and view; declare
whether the view is pinned or changing. Recheck authority when resuming. Keep
page exhaustion separate from search coverage. A change-feed checkpoint tracks
changes since a provider-specific state of a collection. An invalidated
checkpoint requires resynchronization; it cannot yield a successful empty delta.

## Storage operations and SDK boundaries

### Managed exports and attachments

A native provider or adapter may manage access to existing storage dynamically.
The request identifies the source view or volume and revision policy, consumer,
required access semantics (file tree or block device, read-only or writable),
lifetime, and any sharing, consistency or availability constraints. The caller
may require a protocol or leave selection to fulfillment. Advertise server-side
publication and consumer-side attachment independently: a provider able to
export a tree need not be authorized or able to mount it on a client.

| Binding example | Server-side effect | Consumer-side observation |
|---|---|---|
| NFS | Publish the selected tree with an export policy for the admitted clients. | The intended client has mounted the selected export with the required access mode. |
| SMB | Publish a share with the required principal mapping and effective share and filesystem permissions. | The intended session can access the requested tree within those permissions. |
| NVMe over Fabrics (NVMe/TCP, RDMA or FC) | Expose a namespace backed by the selected volume through an authorized subsystem and path. | The intended initiator observes the expected namespace identity and access mode. A connected controller alone is insufficient. |

Use the same lifecycle for additional bindings without treating file access and
raw block access as interchangeable. For example, a read-only grant to a media
directory cannot authorize exporting its underlying volume. Writable block
attachment requires evidence that the requested writer-sharing or fencing
policy is enforced; a second path to one initiator is distinct from a second
writer. Attaching a volume does not authorize formatting or mounting it.

A management contract must let its caller **reconcile** a desired binding,
**inspect** observed state and **release** the binding. Carry a stable request
identity, target binding identity and expected generation for changes. Check
current authority first, then the receipt scoped to caller and binding. Replay
the original result for identical content; reject conflicting reuse. Apply the
expected-generation check only to a new mutation. Serialize that check with
the mutation and its receipt or supply equivalent recoverable reconciliation.
Lost receipt history is uncertain, not a new request. A delayed release of an
old generation cannot detach its replacement. See the [generation management
contract](../../contracts/generation-management-draft-1.json).
Report desired, published, attached, and verified usable
separately, with scopes and observations. On timeout, observe existing state
before retrying. If export succeeds but attachment fails, report the surviving
export and clean up only resources owned by this binding. Never widen an ACL
or silently drop a required locking, flush or durability guarantee to find a
working protocol.

Release and lease expiry withdraw the binding's authority. Report three claims
independently: authority withdrawn; enforcement observed for the named consumer
and generation; and outstanding I/O settled, still pending, or uncertain. Bind
enforcement evidence to the [Control receipt](../core/control.md#records-and-scope).
Do not report bounded revocation complete from configuration acceptance. Report outstanding
I/O, drain or fencing requirements and any unconfirmed revocation explicitly;
stopping discovery is not evidence that existing handles lost access. Preserve
other consumers' grants and the backing data. For example, after releasing one
of two SMB consumers, verify withdrawal for that consumer without deleting the
shared tree or disconnecting the other. A provider unable to meet a requested
revocation deadline must decline that guarantee at admission.

### Object operations

Advertise `resolve`, `search` and `openRepresentation` independently. To open a
pinned result, resolve its view and revision, select a representation satisfying
the requested preservation criterion, then select an authorized replica. A
replica may move without changing the pinned revision. A live entry with a
matching path is insufficient. Writable providers distinguish unlinking an
entry, hiding the current revision, deleting a revision and erasing within a
declared scope. State overwrite or expected-revision semantics for writes;
report blocked, deferred and confirmed deletion distinctly.

[Infrastructure](infrastructure.md) describes placement and replication roles;
[Control](../core/control.md) governs evaluation and disclosure;
[data lifecycle](../core/security-and-data-lifecycle.md) governs retention and
erasure evidence. Advertise callable operations through [service contracts](../core/service-contract.md).
The runtime's `StorageIndexManager.search` is an entry-grain mapping candidate:
its bounded list length is not an exhaustive match count, and its pathname
suppression across host indexes does not establish revision identity.

## Native providers and adapters

A provider can implement this profile natively or expose an existing system
through an adapter. Both are held to the same observable contract. Advertise
which views, result grains, predicates and operations are supported, including
whether a view is read-only. Preserve the source instance, scoped identifier,
revision evidence and effective caller permissions across the boundary. A
provider can contribute only an index, only storage, or both.

| Reference system | What a provider can expose | Distinction callers can rely on |
|---|---|---|
| Jellyfin | A library item, its media sources, and playback representations | A transcoded stream can satisfy a playback request. It cannot satisfy a request for the original file's exact bytes unless byte equivalence is established. Per-user playback state belongs to the user–item relationship. |
| Immich | A photo or video asset, its original and preview, album memberships and indexed metadata | The same asset can appear in several albums. Removing one membership leaves the asset and its other memberships intact. Permission to see a shared album need not expose every metadata field on its assets. |
| ZFS | A dataset's live filesystem view and a named snapshot's point-in-time view | A path in a snapshot selects the historical entry even after the live file is replaced. A read of that snapshot must return its bytes or report it unavailable; it cannot fall back to the live path. |

These are representative capabilities, not required product integrations. For
example, Jellyfin and Immich may index a video stored on ZFS. Each catalog can
answer its part of a search without copying the video to an Ozma store. Return
one revision-level hit across both catalogs only when there is evidence linking
both entries to that revision. A common mount path alone cannot establish that
link: one catalog may still describe the file before it was replaced.

## Acceptance cases

Provider-specific reference cases (informative):

- [Immich external libraries](https://docs.immich.app/features/libraries/): a move
  and rescan can yield a new catalog identity without preserving album annotations.
- [Jellyfin playback](https://jellyfin.org/docs/general/post-install/transcoding/):
  a remux can preserve elementary streams without preserving container bytes.
- [OpenZFS properties](https://openzfs.github.io/openzfs-docs/man/master/7/zfsprops.7.html#guid):
  snapshot GUIDs survive send/receive; equal names do not establish continuity.
  Holds, clones and deferred destruction matter to a deletion claim.
- [S3 versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html):
  hiding the current entry can leave older revisions readable.

The query semantics draw on [WebDAV SEARCH](https://www.rfc-editor.org/rfc/rfc5323#section-5.5.1),
inclusive candidate selection on [Iceberg scan planning](https://iceberg.apache.org/spec/#scan-planning),
revision/bitstream/location separation on [OCFL inventories](https://ocfl.io/1.1/spec/#inventory),
and checkpoint invalidation on [collection synchronization](https://www.rfc-editor.org/rfc/rfc6578#section-3.2).

| Request and evidence | Required observation |
|---|---|
| A filesystem catalog indexes `photos/front.jpg`; an album index lists `Kitchen before remodel`. Both references resolve to the same scoped photo revision. | An object-grain search returns one object. An entry-grain search can return both authorized entries. A separately owned copy with identical bytes remains a distinct object. |
| Remove the album entry and repeat the lookup through the filesystem. | The file reference still resolves; the removed album relationship cannot supply a current match. |
| Search for photos tagged `renovation` in the kitchen. The authorized location index is offline and the catalog only covers tags. | Keep the location predicate. Return verified matches only, with partial coverage unless another authorized source covers the gap. |
| A caller may list photos but cannot query a private album membership. | Neither hits, counts nor facets disclose that membership. The search cannot borrow the index provider's wider authority. |

This profile specifies observable behavior; it introduces no mandatory object
store, index implementation or query wire format.
