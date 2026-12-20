# Ozma Storage IR (draft model)

Storage IR is the storage projection of the [infrastructure graph](infrastructure.md).
It describes storage resources, their native identities, backing and access
relationships, and the evidence behind their capabilities. The
[OzmaFS contracts](ozmafs.md) describe operations on those resources. A
description grants neither data access nor permission to change storage.

The [storage graph](storage-graph.md) is the logical data layer carried by
these resources. It includes file trees, database records, object namespaces
and native graphs as projections with different guarantees.

Providers are interchangeable **for a declared storage intent**. An intent
names the operations and guarantees the caller requires, the properties it
prefers, and the degradations it is willing to accept. The resolver compares
native or composed bindings against that same intent and exposes the
translation before applying it. A candidate can satisfy the same intent with
a different native model and a different backing topology.

## Common graph

- **Resources:** use scoped opaque IDs and typed kinds for physical media,
  block layers, pools, volumes, filesystems, datasets/subvolumes, object
  namespaces, repositories, snapshots, replicas and exports. Record provider
  instance and native identity separately from paths, endpoints and names.
- **Relationships:** model `backedBy`, `memberOf`, `exposes`, `snapshotOf`,
  `cloneOf`, `replicatesTo` and `attachedTo` with scoped endpoints. Preserve
  multiple parents and explicit unknown external backing. Validate cycles in
  backing relationships; do not require every relationship graph to be acyclic.
- **Claims:** distinguish desired configuration, observed state, reservations
  and effective guarantees. Name the layer and accounting scope, evidence
  source, observed time and expiry, and whether coverage is complete. Missing
  or stale evidence does not satisfy a required capability. A replica claim
  identifies a verified revision/watermark and its failure domain.
- **Native detail:** use a provider-qualified, versioned native projection
  alongside common claims. Preserve unsupported details where possible, with
  explicit residuals for unavailable or unrepresentable facts.
  Scope access to native detail independently; native data may contain names,
  paths or topology the caller is not entitled to see.

## Translation, loss and cross-layer features

A translation report names the intent revision, source and target bindings,
and the adapter or composition rule used. For each requested operation and
guarantee, report whether it is preserved natively, supplied by a named
emulation or another layer, weakened/changed, unrepresentable, or unknown.
Include preconditions, evidence, and operational differences visible to the
caller (for example extra I/O, a quiesce requirement, or a changed failure
domain). Distinguish source facts preserved as residual metadata from behavior
actually available at the target. A round-trip export may retain a Git parent
ID as metadata without the target supporting history traversal. Decline a
candidate when a required property is lost or unproven. Apply an optional loss
only under the caller's stated fallback policy and record the effective grant.

Approval binds to the immutable translation report ID and digest, intent and
policy revisions, exact source and target binding IDs and generations, and
the evidence IDs and validity intervals relied on by that report. Include the
identity and generation of every dependency relied on by a guarantee, including
transitive dependencies or an enclosing generation that provably changes
when any of them is replaced or its qualified behavior changes. It also
binds any admitted optional loss. At application, verify the current authority,
binding generations and evidence, including expiry or invalidation, against
that approval. Enforce those preconditions at the effect boundary or under a
reservation or fence that keeps them valid through application. If the provider
cannot do so, decline the application. A changed input, expired evidence or
weaker effective guarantee requires a new report and approval; the resolver
cannot carry approval over to a replacement binding.

Provider substitution and live relationship continuity are separate claims.
For live migration, report preservation of required open modes, pinned
revisions, observation positions, outstanding mutation receipts, and session
state. Name the fence and cutover boundary. Preserve logical open IDs across
approved changes to their backing attachments; the new binding still requires
its own admission. Matching API surfaces and a successful copy do not supply
continuity evidence.

[OzmaDelta copy history](change-ir.md#storage-copies1) records placement requests,
verified replicas, pointer switches and individual removals separately. A
request to move a revision to cold storage can select an existing copy. If
source retirement is required, cutover alone leaves the request incomplete.

A feature can originate at one layer, be composed across layers, and disappear
at an access boundary. Record the providing layer(s), dependency edges,
consistency boundary and the interface that exposes it. Examples:

- A Git commit, an S3 object version and a ZFS snapshot can each fulfill an
  immutable-read intent if the selection and retention requirements are met.
  An S3 version ID alone cannot fulfill Git ancestry or merge semantics. A
  complete Git bundle stored in S3 plus a Git reader can supply read-only
  ancestry and merge-base queries as a composed binding. Merge execution,
  guarded ref updates and recoverable publication are separately declared
  capabilities with their own authority and preconditions. LFS payloads and
  submodule repositories remain separate dependencies.
- An LVM snapshot beneath XFS can supply a point-in-time block image;
  application-consistent recovery may also need a filesystem freeze and an
  application checkpoint. An XFS reflink can be exposed for a local operation
  without surviving an object export. Ceph replication may protect underlying
  bytes without making an RGW operation equivalent to a CephFS transaction.

A cache is another storage resource and a dependency of any residency claim.
Expose the features of the actual access binding: hint-only versus actionable
prefetch, verified-range status, cancellable readahead, reservable residency,
offline access, eviction and revocation behavior. Translation can preserve
pinned reads while losing a cache feature: a provider with opaque internal
caching cannot claim caller-controlled warming or a residency deadline. An
Ozma-managed cache can supply either only if the relevant quota, authority
and verified delivery evidence are available. Report observed cache presence
separately from an admitted residency lease, source retention and backup.

Concurrent opens are also a binding feature. Record supported open modes,
compatibility and enforcement scope, and whether coordination is direct,
arbitrated, or composed across layers. A translation may preserve concurrent
pinned readers and optimistic commits while losing live collaboration. A
collaboration service can supply the missing semantics only when the combined
binding preserves the required edit, authority, checkpoint and failure behavior.
Record whether an open includes an initial-state-to-change-stream boundary,
which events it covers and how gaps are reported. A polling adapter cannot
claim complete observation merely because it can eventually read a newer head.

## Initial provider mappings

| Provider | Common resources and edges | Native distinctions to preserve |
|---|---|---|
| Git | Repository on a local filesystem or opaque service; a commit can anchor a versioned view | Ordered commit parents, tree edges and modes, annotated tags, moving refs and repository hash format stay in the native Git graph. A commit is not a volume snapshot or backup. |
| Ceph | Cluster and pools; RBD images as block resources, CephFS as filesystem resources, RGW as object access backed by Ceph | RADOS pool identities, CRUSH placement and failure domains, replication vs erasure coding, degraded state; distinguish the three access surfaces. |
| S3 | Provider-scoped bucket or access point exposing an object namespace; optional version, replica and retention relationships | Object keys and version IDs, delete markers, Object Lock modes, and advertised provider-specific semantics. An ETag is not generically a content checksum; prefixes are not POSIX directories. |
| ZFS | Pool, vdev/member topology, datasets, zvols, snapshots and clones | Dataset/zvol distinction, GUIDs where available, origin and holds, COW sharing and replication evidence. |
| Btrfs | Filesystem and devices, subvolumes and snapshots | Per-data-class profiles, subvolume IDs/UUIDs, received identity, qgroup sharing/accounting when available. A subvolume does not have independent capacity merely because it is separately mounted. |
| LVM | Physical volumes, volume groups, logical volumes and thin pools | Thin data and metadata headroom, provisioning, snapshot ancestry, allocation and backing identities. LVM does not describe the filesystem mounted on a logical volume. |
| XFS | Filesystem over an admitted block layer; exports/attachments are separate | Filesystem identity, project quotas and reflink support. Snapshots can be supplied by an underlying layer; do not infer a native XFS snapshot capability. |

For example, one observed resource path can join a Git repository to XFS,
then to an LVM logical volume, then to its physical backing. Another can expose
an S3 namespace through Ceph RGW. If the S3 origin is opaque, stop at the
provider boundary. Never add up byte availability at each layer or count two
aliases as two independent copies. Do not infer writable failover, atomic
commits, or POSIX semantics from a resource label.

## SDK delivery

1. Register a Storage IR schema with resource, edge, scoped evidence and
   translation report records,
   including opaque external backing. Validate layered accounting and rejected
   claims on mixed-topology fixtures before publishing the first revision.
2. Qualify read-only mappings: Git on XFS over LVM, ZFS and Btrfs snapshot
   ancestry, S3 versioning with opaque backing, and Ceph RBD/CephFS/RGW with
   explicitly known or unknown failure-domain evidence. Compare observations
   against native tools or APIs. Run the same immutable-read intent against Git,
   S3 and a filesystem snapshot. Include a rejected Git-history substitution
   and a composed binding that retains read-only history without admitting
   writes. Change an outer binding generation, replace a relied-on cache or
   arbitrator without changing the outer binding, or expire evidence after
   approval and verify that the old approval cannot apply. Compare effective behavior,
   residual metadata, semantic loss and unavailable facts separately.
3. Publish scoped discovery/observation operations. Qualify admission and
   mutating operations separately for each provider and API surface.

This draft defines the model and qualification targets. It does not register
a schema or claim that any provider mapping is implemented.
