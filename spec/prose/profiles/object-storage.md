# Draft profile: objects, storage views and indexed search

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

## Searching by aperture

A caller specifies the objects, relationships, views and metadata distinctions
of interest, the grain of results (objects, revisions or entries), and which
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

Bind a page cursor to the caller context, query, result grain and view; declare
whether the view is pinned or changing. Recheck authority when resuming. Keep
page exhaustion separate from search coverage. A change-feed checkpoint tracks
changes since a provider-specific state of a collection. An invalidated
checkpoint requires resynchronization; it cannot yield a successful empty delta.

## Storage operations and SDK boundaries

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
