# Read-only embedded Linux projections

The `ozmapack_squashfs.export` host adapter verifies an externally selected
current head and builds a standard SquashFS 4 image using Linux squashfs-tools.
Devices use a normal kernel driver with the chosen decompressor. No Ozma runtime
is needed for direct filesystem access. Use separate writable storage or an
overlay for mutable state. Check the target kernel's codec and block-size support.

* `backup` projects a directory backup at the filesystem root. Hard-link groups
  are retained. Symlinks remain inert target text unless explicitly enabled;
  the backup recovery safety restrictions apply. Use this for a prepared tree.
* `binary` verifies the release index, matches the selected Linux ELF target
  (little-endian x86-64, AArch64 or RV64) and installs programs under `/bin`
  with mode 0755 and the original `/release.json`. The original release can
  describe more targets. Runtime libraries must be provided separately.
* `pack` hydrates a compact `/content.ozma` with historical bindings, including
  data from authorized external block stores. Explicit links remain links.
  Use an OzmaPack reader for this file. The outer image is plaintext.

Defaults: gzip, 128 KiB data blocks, 4 KiB length alignment. Independent
parameters: 4 KiB–1 MiB power-of-two blocks, gzip, xz, zstd, lz4, lzo or
uncompressed, 4 KiB–16 MiB power-of-two alignment, optional final byte cap.
`sd=True` writes one non-active type 83 MBR partition at max(1 MiB, alignment)
using 512-byte logical sectors. The partition extends through the padded end.
The image has no bootloader, kernel, partition growth or writable data volume.
Use raw output when incorporating the filesystem into a board-specific layout.

The builder uses one worker, normalizes timestamps to zero and ownership to
root, omits xattrs and uses standard duplicate detection and fragments. Pin
the tools and inputs for repeatability. Host staging requires space for the
projected files and images. A size budget checks output before publication;
it does not bound temporary space. Only new regular files are published.
The receipt associates source head, geometry and physical SHA-256. Authenticate
the receipt separately. A SquashFS superblock check is not verified boot.
