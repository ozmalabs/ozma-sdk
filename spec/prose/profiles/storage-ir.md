# Ozma Storage IR (draft model)

Storage IR is the storage projection of the [infrastructure graph](infrastructure.md).
It describes storage resources, their native identities, backing and access
relationships, and the evidence behind their capabilities. The
[OzmaFS contracts](ozmafs.md) describe operations on those resources. A
description grants neither data access nor permission to change storage.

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
  alongside common claims. Preserve unsupported details when round-trip is
  claimed, with explicit residuals for unavailable or unrepresentable facts.
  Scope access to native detail independently; native data may contain names,
  paths or topology the caller is not entitled to see.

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

1. Register a Storage IR schema with resource, edge and scoped evidence records,
   including opaque external backing. Validate layered accounting and rejected
   claims on mixed-topology fixtures before publishing the first revision.
2. Qualify read-only mappings: Git on XFS over LVM, ZFS and Btrfs snapshot
   ancestry, S3 versioning with opaque backing, and Ceph RBD/CephFS/RGW with
   explicitly known or unknown failure-domain evidence. Compare observations
   against native tools or APIs. Report semantic loss and unavailable facts.
3. Publish scoped discovery/observation operations. Qualify admission and
   mutating operations separately for each provider and API surface.

This draft defines the model and qualification targets. It does not register
a schema or claim that any provider mapping is implemented.
