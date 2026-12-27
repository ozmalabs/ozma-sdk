# OzmaOS distribution decision

OzmaPack is the native OzmaOS distribution format. A release is a typed
collection of resources. Filesystem projections, placement, publisher trust,
admission, host grants and observed execution remain separate. The experimental
`org.ozma.os.release/1` profile binds exactly the named decoded byte streams,
their sizes and SHA-256 digests, a logical ID, profile, release version, target
and a sorted set of capability IDs. Canonical bytes are sorted-key compact JSON
with ASCII identifiers (see `ozma_sdk.ozmaos_pack.release`). SHA-256 of the
schema name, NUL and those bytes identifies a release. Neither the release
index nor signatures include themselves in the content list. Signing an index
does not grant permission to run it. Never execute unlisted package members.

Preserve existing author-manifest digest schemes. A portable source digest,
target release ID, executable digest, deployment digest, package generation and
physical image digest answer different questions. Tools must not substitute
one for another. An existing OzmaOS v3 signed manifest envelope can attest
the release index as an artifact. A separate v3 envelope binds the executable
to the same runtime manifest. Verify both with externally provisioned trust.
An installer must independently validate the target, profile, allowed member
set, quotas, monotonic update policy and host grants before activation.

Profile names include application, component, library, service, driver,
provider, runtime, system, boot, update, recovery and workspace. Naming a
profile does not implement its loader. The first qualified consumer is the
Linux Dashboard development fixture. Keep application data and organizational
state outside replaceable releases. Boot remains subject to a bounded reader
that can operate without a database engine. No boot or kernel loader is
specified by this release contract.

## OZBOOT01 projection

For a bounded export, call `ozma_sdk.ozmapack_boot.export(pack, path, keys,
at=point, max_logical_bytes=limit)`. The inclusive nonnegative integer limit
counts each selected name's full logical size at that generation, including
zero-filled gaps and shared content. Over-budget selections fail before
staging or payload reads. Omitting the limit or passing `None` leaves the
payload unrestricted. Budget header, directory and alignment space separately.

The independent `ozmapack-boot` Rust crate uses `no_std`, no heap, and a host
`Device` providing stable offset reads. The SDK exporter writes selected
native resources at 4096-byte alignment. An 88-byte little-endian header
`<8sIIQ32s32s>` contains magic `OZBOOT01`, version 1, page size 4096,
entry count (1..65536), source generation digest and SHA-256 of the packed
directory entries excluding padding between directory and payloads. Entries
start at offset 4096, in increasing UTF-8 key order. `<128sQQ32s32s48x>`
contains a NUL-padded key, absolute offset, byte size, revision digest and
SHA-256 of payload. Keys are at most 127 bytes. Lookup verifies a separately
trusted SHA-256 header commitment, streams the directory in 4 KiB pages and
verifies directory integrity. Call `Entry.verify` before using payloads.
The host must secure the pin and keep the device immutable through use.
This projects a selected generation; no SQLite, signing key, update authority
or bootloader is embedded.
