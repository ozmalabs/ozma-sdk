# OzmaPack storage review and experimental profiles

The [logical contract](ozmapack.md) is independent of placement. The compact
SQLite profile is the default. Keep an aligned volume for direct extent access
or physical sharing. Use a thin catalog for external leaf storage. Sealing an
image or transforming a resource creates new physical bytes.

## Second investigation

* [Btrfs copy-on-write](https://btrfs.readthedocs.io/en/latest/dev/dev-btrfs-design.html),
  [EROFS](https://docs.kernel.org/filesystems/erofs.html) and
  [FICLONERANGE](https://man7.org/linux/man-pages/man2/ioctl_ficlonerange.2.html):
  separate immutable logical blocks, shared physical extents and host alignment.
  The host controls allocation. An aligned offset does not guarantee direct I/O,
  sector placement, contiguous physical storage or atomic device writes.
* [CephFS layouts](https://docs.ceph.com/en/latest/cephfs/file-layouts/) and
  [Zarr sharding](https://zarr-specs.readthedocs.io/en/latest/v3/codecs/sharding-indexed/index.html):
  placement and fetch units can differ from graph or application boundaries.
* [OCI descriptors](https://github.com/opencontainers/image-spec/blob/main/descriptor.md),
  [nested indexes](https://github.com/opencontainers/image-spec/blob/main/image-index.md)
  and [Merkle DAGs](https://docs.ipfs.tech/concepts/merkle-dag/): pin the logical
  target and immutable content separately. Resolvers are caller-owned. Links
  carry no implicit authority or network access.
* [RFC 9110 ranges](https://www.rfc-editor.org/rfc/rfc9110.html#section-14) and
  [S3 GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html):
  a remote OzmaFS provider must enforce version pins, exact offsets and lengths.
  Reject an ignored range request. No arbitrary URL fetching by the parser.
* [OpenZFS send](https://openzfs.github.io/openzfs-docs/man/master/8/zfs-send.8.html)
  and [record definitions](https://github.com/openzfs/zfs/blob/master/include/sys/zfs_ioctl.h):
  preserve the original replay stream. A stream does not convey the original
  pool's physical allocations. Incremental GUIDs are prerequisites, not proof
  that a receiver has the right base.

Prototype measurements: 10,000 distinct 32-byte values occupied 5,988,352
bytes in compact form versus 46,817,280 and 661,217,280 bytes at 4 and 64 KiB
alignment. The latter figures are logical file lengths, including sparse holes.
A one-byte mutation appended about 5.7 MiB because the prototype checkpoints
the entire catalog. Opening over a range provider fetched 5,726,496 bytes.
Before bounded caching, wrapping an 8 MiB payload in three nested volumes
raised a cold one-byte read from 132,242 to 7,404,766 transferred bytes.
Prefer links over deep nesting. A paged remote catalog and incremental catalog
checkpoints are open work. No POSIX writeback, automatic replication or
distributed consensus is implied.

## Restore policy

`resource.restore(path, mode='independent')` streams decoded bytes to a fresh
file, fsyncs it and compares a complete readback before no-overwrite publication.
Every output has its own inode. This path issues no range clone, hard link to
the original, or optimized filesystem copy. Transparent host deduplication
may still share allocations. Use `mode='shared'` to require kernel range
cloning instead. Neither mode overwrites an existing destination. For an
entire catalog use `pack.standalone(path)` to hydrate external blocks into a
new compact package including all historical generations. Internal immutable
deduplication remains; explicit package links stay links. Resolve links via
the host before restoring linked files. A ZFS replay stream restores as a
stream, not a mounted filesystem; receiver allocation is controlled by ZFS.

## Volume profile

Two 64 KiB root slots at offsets 0 and 65536. Each starts with little-endian
`<8sIIQQQQ32s32s`: `OZMAPK01`, version 1, alignment, serial, catalog offset,
catalog length, committed end, logical head digest, catalog SHA-256. Follow
with SHA-256 of the header. Select the highest valid serial in its parity
slot, rejecting unsupported fields and catalog corruption. Linux writers
lock, check serial, truncate only uncommitted tail, append data and catalog,
fsync, switch slots and fsync. Reopen after failure. The private local catalog
is SQLite application OZPK version 2, with `blocks.data` replaced by `<QI>`
offset and length. Extent starts use power-of-two alignment 4 KiB to 16 MiB;
a shared run may contain multiple consecutive 64 KiB leaves. Root slots and
data are distinct. Snapshots repack by default. `reflink=True` requests a
strict filesystem clone; unsupported geometry or devices fail. Data must
already be in stored form. The range export requires cloneable contiguous
runs; scattered or unaligned tails can be refused. No silent copy fallback.

## Distribution and optional codecs

`Package.open(PinnedFile(...))` opens remote volumes. Host keeps provider and
parent packages alive. `workspace.link` binds package, generation, resource,
representation and revision; `follow` enforces a bounded chain. `nest` embeds
a snapshot. `thin(path,publish=...)` exports compact local leaves to a store;
`Package.open(path,blocks=...)` verifies fetched blocks. Store retention and
authorization are host responsibilities. Shared content is immutable. `clone`
reuses a tree, `patch` replaces touched paths. Full verification needs all
reachable blocks. It does not follow links or verify external authority.

`Codec(compress=True,key_id='k')` optionally compresses with zlib then uses
the cryptography library's AES-256-GCM with a fresh 96-bit nonce per frame.
Keys come from a trusted resolver. A callable may select different settings
per 64 KiB frame. `OZFRAME1` header `<8s16sQQ>` contains random stream ID,
logical size and count. Each `<QII64s12s32s>` entry contains offset, stored
length, flags (1 zlib, 2 GCM), padded UTF-8 key ID, nonce and SHA-256 of AAD
and stored bytes. AAD `<8s16sQQQII64s12s>` binds magic, stream ID, logical
size, frame number, offset, length, flags, key ID, nonce. Enforce `require_key`
for protected images and a separately trusted head for origin/rollback. Raw
`Resource.read` addresses encoded bytes; `pinned()`/`open()` decode them.
Per-resource transforms leave catalog metadata visible. `seal` covers a whole
immutable image, still revealing sizes, flags and key IDs. Temporary plaintext
catalog and staging files require trusted local storage. Independent encryption
does not deduplicate plaintext. Reflink existing ciphertext to preserve sharing.

## ZFS profile

`ozmapack_zfs.ingest` accepts one full or incremental filesystem/volume
substream using the SDK ChangeIR feature allowlist. Reject compound, resumed,
redacted, unsupported, truncated and trailing streams. Verify replay checksums,
retain exact bytes and a `<QQI4x>` offset, length, kind index. Export validates
before emitting bytes. No pool access or automatic receive. Tests include
synthetic streams and optional native `zstream dump` verification.
## Shared block dependencies

For an already trusted, stable local catalog, select committed bindings
explicitly. A pin includes the generation as well as the revision because
retained generations can refer to the same revision.

```python
from ozma_sdk.ozmapack_dependencies import Pin, dependencies

point = pack.head
pins = [Pin(point, key, 'native', pack.resolve(key, at=point).revision)
        for key in ('source', 'table')]
inventory = dependencies(pack, pins)
for digest, block in inventory.blocks.items():
    dependents = [inventory.pins[i] for i in block.references]
```

Each distinct block is read once. Child slots preserve repeated references;
the dependent list counts each request once per block. Keep protection and
cache requirements attached to each request, including when one resource's
root is another's leaf. Sharing a block does not create an independent copy.
The inventory covers only the supplied pins: absence from this result cannot
authorize deletion or reduced protection. Catalog, lineage, lookup data and
volume bootstrap state require separate recovery evidence. External block
providers are excluded. Links and nested packages are not followed.

Requests are limited to 128 pins, 8192 distinct blocks, 65536 child slots
and 65536 request-to-block memberships. Callers can lower the latter three
limits with `max_blocks`, `max_edges` and `max_memberships`. Exceeding a
limit raises an error without returning a partial inventory.

## Optional volatile cache for thin reads

Use one read-only compact `Package` per trusted origin and authorization scope.
After opening with `blocks=fetch`, before handing out any resource views:

```python
with Package.open(path, blocks=fetch) as pack:
    pack.enable_block_cache(max_bytes=256 * 1024,
                            authorize=check_live_access_and_presence,
                            admit=lambda key, size: key in cacheable_ids)
    data = pack.resolve(name).read(offset, length)
    stats = pack.block_cache_info()
    pack.evict_block(block_id)  # True if removed
    pack.clear_block_cache()   # lifetime counters survive
```

`authorize(key)` must freshly check that this caller may read this immutable
block **and** that it remains available at the origin. It runs before every
external access, including hits, bypasses and verification. Only literal `True`
passes. Denial or exceptions fail the read and discard that entry. `fetch` must
still enforce its own access rules. Never use a constant grant, a cached grant,
or possession of a digest as evidence. If access and presence cannot be checked
independently of fetching, leave caching disabled. A hit cannot detect a change
in remote bytes while the origin reports continued availability. This is a
point-in-time grant, not atomic coordination with a remote service.

Authorize package, generation, binding and operation separately before exposing
views; these callbacks see only a block ID within one handle's scope. Do not
share a handle across principals or policies. Keep the provider fixed. Close
on revocation or context change and discard outstanding views and caller buffers.
Use synchronous, non-reentrant callbacks on the owning SQLite thread. Do not
mutate the handle inside callbacks. A cache is not a sandbox against code with
access to the Python process. Keep residency and counters private to the host.

`admit(key, size)` runs on each eligible resource leaf access, including hits.
Only literal `True` allows reuse and retention. Bypass drops any prior entry
and fetches fresh bytes. Zero quota disables retention; oversized or empty
leaves bypass. Only immutable external leaf bytes passing the existing size
and content checks enter RAM. Hits recheck length and content. Branches and
local data are never admitted. `verify()` and `standalone()` require fresh
origin reads and do not populate the cache. Explicit resource reads (including
streams and resource restores) can use authorized hits. `Package.block()`
continues to expose only local blocks.

Optional `admit_range(key, size, offset, length)` further restricts caching of
an external leaf. It runs on each eligible access (including a potential hit)
only after live authorization and a literal `True` from mandatory `admit`.
The offset is relative to this leaf; length is the requested intersection
after EOF clipping and splitting at leaf boundaries. `size` is the actual
leaf size, including short tails. For example, a caller can supply
`admit_range=lambda key, size, offset, length: length < size` to retain only
partial reads. Omitting the hook or passing `None` keeps existing behavior.
Anything other than literal `True` from the hook drops any resident entry
and bypasses to the origin. Exceptions discard the entry and fail the read.
The callback controls whole-leaf retention and reuse only. A partial read
can still fetch and retain a full leaf. It confers no access or subrange
permissions. Keep range metadata private to the trusted caller. No hook is
run for empty reads, local data, branches, verification or hydration.

The nonnegative integer quota covers retained payload bytes per handle, not
Python overhead, transient buffers, process memory or other open handles.
Pressure evicts least recently used entries. `block_cache_info()` returns
`None` when disabled, otherwise a snapshot: `resident` IDs in LRU order,
`resident_bytes`, `max_bytes`, `hits`, eligible `misses`, `bypasses`, attempted
origin `fetches`, `admissions`, individual `evictions` (including explicit
removal and policy invalidation), and cache-path `errors`. A bulk clear drops
all entries without counting individual evictions. Closing drops cache state.
There are no dirty entries, writeback, persistence, offline access grants or
retention guarantees. Clear releases references; it cannot erase copies held
elsewhere or control swap. Never count residency as a durable copy.

Measure provider bytes alongside hits when choosing admission. A sequential
read of a complete 64 KiB leaf can bypass the cache without fetching it
again. Four adjacent 16 KiB requests for that same leaf can each fetch all
64 KiB if bypassed. Keeping the current leaf can therefore reduce traffic
even when it displaces small pages and reduces the total number of hits.

`pack.block_cache_peak_bytes()` returns the largest simultaneous resident
leaf payload since cache enablement across all partitions. It returns `None`
when disabled and starts at zero on each newly enabled handle. It includes
admissions evicted within a single range read, even if a later leaf fails.
Clearing the cache preserves this peak. Closing the handle discards it.
Use a fresh handle for each independent workload trial. This count excludes
temporary buffers and other process memory.

`pack.block_cache_traffic()` returns `None` when disabled. Otherwise it
reports cumulative `provider_bytes` and `cached_leaf_bytes` for this handle.
The former counts bytes returned by the external provider, including rejected
byte strings and reads for verification or hydration. The latter counts full
verified leaves reused on hits. A small range can count a whole leaf. These
totals exclude transport overhead and any underlying replica or shard reads
inside the provider. Clearing the cache preserves both totals.

### Optional fixed partitions on one thin handle

Omit `partitions` and `claims` to keep one shared LRU and the existing
report shape. To isolate eviction pressure, supply both when enabling the
cache. For example, given an authorized inventory of all relevant pins and
a caller-chosen `classes` tuple aligned with those pins:

```python
claims = [(digest, classes[i])
          for digest, dep in inventory.blocks.items() if not dep.height
          for i in dep.references]
pack.enable_block_cache(max_bytes=128 * 1024,
                        partitions={'index': 48 * 1024, 'log': 80 * 1024},
                        claims=claims, authorize=check_live_access_and_presence,
                        admit=allow_retention)
```

The example quotas are illustrative. `partitions` is a dictionary of 1–64
SDK identifiers to nonnegative integer byte quotas. Their sum cannot exceed
`max_bytes`. Unassigned or idle space is never borrowed. Each partition has
its own LRU. An oversized leaf or zero partition quota bypasses retention.
The payload cap excludes classification metadata and Python overhead.

`claims` is a list or tuple of up to 65536 `(leaf_digest, partition_name)`
pairs. Submit every applicable claim, including repeats, before collapsing
by digest. One digest has one entry across all aliases and history. Repeated
identical names agree. Missing claims, `None`, unknown names or conflicting
names bypass retention for that digest. Malformed inputs raise `ValueError`.
The SDK cannot detect omitted references. If classification is incomplete,
include an explicit `None` claim or leave the digest unclassified. Supply
only evidence appropriate to the handle's single authorization scope.

The cache snapshots both inputs at enablement; reopen for a changed scope or
classification. Live authorization still runs on every external access.
Eligible reads still require `admit` and any supplied `admit_range`, including
hits. A partition confers no authority, durability or minimum residency.
The existing counters and `block_cache_traffic()` remain handle-wide.
`block_cache_info()` additionally reports `partitions[name]` with `max_bytes`,
`resident_bytes` and `resident` in partition LRU order. The top-level order
tracks recency across the handle; only partition order determines victims.

### Deriving partition claims from pinned resources

For a trusted local catalog, pair each authorized `Request` with its proposed
partition. Include every relevant alias and retained revision, even if two
requests reference identical bytes.

```python
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims

quotas = {'index': 49152, 'log': 81920}
report = project_cache_claims(
    local, expected_package,
    [Declaration(index_request, 'index'), Declaration(log_request, 'log')],
    scopes=('ram',), scope='ram', partitions=tuple(quotas))
```

`report.leaves[digest].references` indexes the original declarations. A leaf
receives a named claim only when every supplied reference explicitly permits
the requested scope and selects the same configured partition. For example,
a page shared between the index and log above gets `None` for both references.
Missing requirements, unknown assignments and unsupported requested scopes
also bypass retention. `scopes` must include the vocabulary used by the
requirements; malformed declarations raise an error.

Only after independently establishing complete coverage for the intended
handle, pass `partitions=quotas, claims=report.claims` to `enable_block_cache`
on the corresponding thin package. Projection cannot discover omitted aliases
or grant access. A warm hit can still return correct bytes after an underlying
piece becomes corrupt. Verify current source pieces independently of the cache.
