# OZMARO01: native immutable OzmaPack projection (experimental)

## Bounding logical export work

The Python exporter accepts an optional inclusive limit, for example
`export(pack, path, expected=pack.head, max_logical_bytes=1 << 30)` for
1 GiB. It counts each distinct referenced revision once across history,
including retired resources. Different revisions sharing a root each count
their full logical length. Shrinking a sparse file does not remove its
earlier revisions from this calculation.

An over-budget export raises `ValueError` before payload reads, staging or
publication. The default (`None`) imposes no limit. This option does not
bound metadata, scratch space or the physical size of the resulting image.

## Design review

* [EROFS](https://docs.kernel.org/filesystems/erofs.html) is the closest
  embedded filesystem analogue. Its compact metadata, chunk indexes, shared
  extents and tail packing inform our dense payload arena. We chose fixed
  logical blocks and variable stored lengths for simple range arithmetic.
  This sacrifices direct aligned mapping of raw extents.
* [Composefs](https://github.com/containers/composefs) separates metadata,
  shared content and trust. This projection uses immutable shared offsets in
  one file. External links remain data; no implicit resolver runs on device.
* [PMTiles v3](https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md)
  bounds its initial directory fetch. We use a 4 KiB header and independently
  addressable pages. The root is at the end, costing a second cold request.
* [fs-verity](https://docs.kernel.org/filesystems/fsverity.html) demonstrates
  demand verification from an external commitment. Parent records here commit
  child pages, and leaves commit stored bytes before decompression.
* Compared with the existing SquashFS adapter, this retains native resource,
  representation, change and graph identities. Compared with OZBOOT01's full
  directory scan, point queries descend a bounded tree. Keep OZBOOT01 for
  simple aligned boot payloads and SquashFS for Linux mounts.

## Wire contract

Start at byte zero. Integers little endian except sortable key suffixes. SHA-256
throughout. The host distributes a trusted digest of the entire first 4096
bytes separately. That page starts with `<8sIIQQ32sQ32s>`: magic OZMARO01,
logical block bytes (4096..65536 power of two), root level (0..15), image
length, head sequence, head generation digest, absolute root offset, root
digest. Zero-fill unused bytes. Dense stored values follow, then alignment
padding and 4096-byte index pages in bottom-up order. Root is the final page.

Each page has u8 level, u8 count (1..45), sorted 89-byte records and zero
padding. A record is a 41-byte key and `<QII32s>` value. Internal keys are
child minima; descend via greatest key <= requested. Internal values are
absolute child offset, 4096, 4096 and page digest. Level zero is a leaf.
Extent values give offset, stored length, plain length and digest of stored
bytes. Equal lengths mean raw; smaller stored length means one zlib stream.
Identical plain values share an extent. Metadata documents are compact UTF-8
JSON with sorted object keys, maximum 4 MiB decoded; payload blocks use the
header limit. A key is ASCII tag, 32-byte identifier and big-endian u64 suffix.
Unspecified fields are zero. Digests in JSON are lowercase hex.

| Tag | Identifier / suffix | Value |
|---|---|---|
| P | zero / 0 | package ID document |
| G | generation / 0 | sequence in offset field |
| H | zero / sequence | generation in digest field |
| B | SHA256(UTF-8 resource, NUL, UTF-8 representation) / sequence | size in offset, revision in digest, zero digest for retirement; floor lookup within identifier |
| M | revision / 0 | document `[resource,rep,kind,metadata,size,originalRoot,height]` |
| D | revision / block number | stored resource extent |
| C | change digest / 0 | document `[sequence,position,resource,rep,prior,revision,previous,evidenceText]` |
| L | zero / sequence × 4096 + position | change in digest field |
| I,O | SHA256(UTF-8 object or subject) / same as L | edge revision in digest field; filter by live B binding |

The host writer verifies its source and uses a disk-backed SQLite sort index.
The image has no SQLite catalog. Python `Image` accepts a path or `PinnedFile`;
its LRU holds eight decoded pages by default. Rust `ozmapack-boot::readonly`
uses a host Device, one page and two caller block buffers, plus decoder state
with feature `deflate`. Disable compression for builds without that feature.
Rust covers generation-based binding and block lookup; graph and change queries
are Python APIs. Encoded resources expose stored frames, without key discovery.
Verification checks reachable pages and extents, excluding unreferenced padding;
it assumes a trusted projection builder and does not re-prove source lineage.
Keep devices immutable and authenticate pins independently. No filesystem mount,
bootloader, update transaction or automatic execution is defined.

## Experimental extent extensions

For D values, stored length uses the high four bits as a selector. Zero keeps
the original raw/zlib rule. One stores up to 32 plain bytes inline in the digest
field, padded with zeros and authenticated by the leaf page. Two uses the digest
of plain external bytes with offset zero. In both cases low 28 bits equal plain
length. Three is raw LZ4 block, four is a single size-declared Zstandard frame;
the digest covers compressed bytes. Python supports these through optional
`lz4` and `zstandard` modules and explicit `publish(hash,bytes)`/`blocks(hash,n)`
callbacks. No automatic network access. Select `direct` IDs to force local raw
power-of-two aligned blocks. Verify each span before mapping a stable device.
Rust supports inline, raw and optionally zlib; unsupported encodings fail closed.

### Rust external block reads

`ozmapack_boot::readonly::Image::read_block` remains local-only. To read an
image that also contains external payloads, use `read_pinned_block` with an
independently approved `ReadPin` (header hash, generation, name,
representation and revision). Keep the device stable. The reader resolves
the binding on that image before reading the requested block index.

```rust
let n = image.read_pinned_block(pin, index, &mut page, scratch, out,
                                (&mut remaining, &mut provider))?;
consume(&out[..n]);
```

Supply a 4 KiB page and separate scratch and output buffers large enough for
the full block. Share an `ExternalBudget` across reads. Each external
occurrence with sufficient budget requires `ExternalBlocks::approve`, even
when the digest repeats. Approval must perform no retrieval. Denial or a
short budget consumes nothing. Before `fetch`, the reader charges one call
and the full plaintext size, including failed attempts. It never retries.
The provider must enforce current grants and separately bound any internal
retries or fragment traffic. Local blocks use neither callback.

External bytes are copied from scratch only after the returned length and
SHA-256 match. Discard all buffers on error: scratch can contain unverified
bytes and local decompression can write a partial output. A successful read
checks one occurrence; it does not establish availability of other blocks
or completeness of historical revisions.

### Exporting for the original readers

Python and Rust readers from `92492469` predate inline data. Both gained
support in `da8cbaaf`. The current exporter stores non-direct payload blocks
of 1–32 bytes inline, including short final blocks of larger resources.
Empty resources have no payload blocks. `compress=False` and `codec="none"`
still allow inline data.

For local raw payloads readable by both original readers without Rust
`deflate`, use `export(pack, path, expected=pack.head, direct=names,
codec="none")` with every resource ID referenced across the exported history,
including retired IDs. `direct` applies by name across representations and
revisions. Raw alignment can increase image size.

### Relationship queries and incremental construction

The A tag maps relationship revision / 0 to the B binding identifier in the
digest field. New Rust edge queries require it. Change and edge IDs are paged
by caller buffers. Older images without A can be re-exported. Incremental
construction accepts an authenticated ancestor image and reuses matching
encoded extents and identical index pages. It still walks source history,
rebuilds index keys and emits a complete new file. No in-place mutations.

### Reconciling an interrupted export

External `publish` writes can survive an export error, even when the destination
already exists. An error after linking can also leave a complete image. Before
retrying, inspect the destination and external store. If the image verifies
against an independently trusted expected pin with all required blocks, keep it
without retrying. Otherwise preserve any existing file and reconcile published
blocks before exporting to an unused path.
