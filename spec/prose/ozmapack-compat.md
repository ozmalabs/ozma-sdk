# Snap, Flatpak and AppImage inventory for OzmaPack

The experimental Python adapter takes a stable, externally staged application
tree. Use an unprivileged offline worker with bounded CPU, memory and disk.
Do not give it package-manager credentials or access to live installation
state. Snap requires PyYAML. From the SDK root:

```sh
PYTHONPATH=python python3 -m ozma_sdk.ozmapack_compat snap SNAP_TREE snap.pack
PYTHONPATH=python python3 -m ozma_sdk.ozmapack_compat flatpak FLATPAK_TREE flatpak.pack
```

Supply the Snap root containing `meta/snap.yaml`, or a Flatpak deployment
containing `metadata` and `files/`. Capture uses the [backup profile](ozmapack-backup.md)
and reads declarations from the resulting pinned generation. The inventory
includes the source name, metadata digest and parsed declarations; retain
the original metadata bytes for fidelity. INI and YAML parsing cover a
subset of upstream syntax. Treat all fields as untrusted display data.
No exported command, hook or permission is applied. The snapshot does not
certify publisher identity, dependency completeness, ownership or xattrs.
Never promote a backup tree directly into an executable release.

## Type 2 AppImage import

Use a host-approved SHA-256 obtained independently from the file. In the
same restricted Linux worker, install `squashfs-tools` (tested with 4.6.1):

```sh
PYTHONPATH=python python3 -m ozma_sdk.ozmapack_appimage Viewer.AppImage NEW.pack \
  --sha256 "$APPROVED_DIGEST" --architecture x86_64
```

The adapter stores the complete original bytes under `compat:appimage`,
including the runtime and any embedded signatures. It accepts little-endian
ELF64 x86_64 or aarch64 Type 2 layouts up to 8 GiB with SquashFS immediately
after the section table. Budget space for the input copy, snapshot and
verification copy. Type 1 ISO images and other layouts are unsupported.
`unsquashfs` lists the root `AppRun` entry without mounting, extracting the
tree or executing the runtime. Symlinks remain unresolved. This checks the
inventory shape only; it does not prove executability, validate every filesystem
entry, authenticate embedded signatures or follow update URLs. Reapprove each
new digest. Never use the digest as a persistent publisher identity.

The test suite accepts `APPIMAGE_TEST_RUNTIME` pointing to an upstream
[Type 2 x86-64 runtime](https://github.com/AppImage/type2-runtime) for fixture
construction. It never executes that file.

### Explicit guest staging

For a small, separately approved CLI experiment the Python SDK exposes
`ozma_sdk.ozmapack_guest.stage(pack_path, generation, root, ecosystem, command)`.
Use a new directory under a private parent and the exact head retained from
the authenticated importer. The result is an absolute **guest** command path.
The function publishes an inert directory atomically on Linux. Host launchers
must independently authorize the identity, generation and command. A pack
alone cannot demonstrate how it was imported or whether it is still current.

* `flatpak` requires the declared `bin/COMMAND` and an x86-64 direct runtime
  captured by the signed importer. Only regular files and directories below
  `files/` are projected into `app/` and `usr/`. The app and runtime together
  may contain up to 8192 projected entries and 64 MiB of payload. The nested
  runtime pack is separately limited to 64 MiB. Symlinks, special files and
  unsupported names fail staging. `extensions=[NAME, ...]` selects up to eight
  direct app extensions from the approved pack. Each must declare a fresh
  directory under `extensions/`; the combined projection shares the limits.
* `snap` stages a `compat:snap` image up to 64 MiB as `image.snap`. Only new
  Store imports can list eligible simple `bin/NAME` commands in the pinned
  resource metadata. The development subset excludes classic/devmode, base
  dependencies, hooks declared in metadata, layouts and interface requests.
  Older packs need a fresh authenticated import. Extraction belongs inside
  the disposable guest. The SDK does not mount or launch the image.

For strict Store snaps with a base and relative `bin/` chains, use
`ozmapack_snap_base.stage_extended(pack, head, root, command, base=...)`.
Supply `pack_path`, `generation`, `expected_name`, `expected_snap_id` and
`assertions` for the base. The importer records the chain and declared base.
Staging verifies the base against Store assertions and publishes both images
(128 MiB each maximum) together. The returned argv is guest-only.
For per-command literal settings, pass `environment={}` as a separate empty
output dictionary and apply it only inside the guest. Accepted keys are `LANG`,
`LC_ALL`, `MODE` and `APP_` names with uppercase ASCII, digits and underscores.
The SDK limits the map to 32 values of at most 256 ASCII characters each.
An exact core22 `tree` launcher template is handled separately: the VM constructs
its own search paths and supplies no home or removable-media interface.
The SDK rejects duplicate commands and never evaluates environment expressions.

### Flathub qualification

`python3 -m ozma_sdk.ozmapack_flatpak_remote --app-ref APP_REF --app-commit SHA --runtime-commit SHA`
checks the signed summary at `https://dl.flathub.org/repo/`. The configuration
key is pinned by SHA-256. Its primary fingerprint is
`6E5C05D979C76DAF93C081354184DD4D907A7CAE`. Rotate the pin only after an
independent key check. Each exact commit and detached metadata object is
limited to 2 MiB. OSTree verifies the commit signature before the SDK reads
`xa.ref` and the application's `xa.metadata` runtime declaration. The result
reports `payloads_verified=false`. Omitting the runtime pin returns the
declared runtime ref without verifying a runtime commit.

For complete trees already available in an operator-approved local OSTree
repository, call `verify_local_payloads(source, app_ref=..., app_commit=...,
runtime_commit=..., keyring=..., keyring_sha256=...)` in the same module.
This requires space for a temporary archive repository. It verifies both
commits, checksums, ref bindings and the declared runtime, and runs `ostree fsck`.
It does not attest freshness, resolve extensions, install or execute the app.

### Signed graphical runtime

`ozmapack-update runtime REPO ROOT STATE MINIMUM_VERSION` uses the existing
offline Core repository loader and lock. Publish a terminating `runtime`
delegation for `runtime/*` alongside `core`. Its `runtime/index.json` has
schema `org.ozma.runtime-bundles/1` and a `bundles` array of `version`,
`target`, `length` and lowercase `sha256` values. Publish `profile` and `arch`
on each entry for consumers using `--profile minimal --arch x86_64`. A missing
field cannot satisfy a filter. The updater chooses the highest eligible numeric
dotted version and rejects a tie. Both index and payload must be delegated targets.
After a successful fetch it preserves every digest in the current index across
profiles and removes obsolete regular cache files only when their content
matches their digest name. Use separate state directories per repository.
Private `STATE/runtime-cache/SHA256` objects are verified against refreshed
metadata even when the payload is already cached. The JSON result contains
the selected version, target, digest, length and cache path. Verify identity
and publisher approval separately before use. `tools/test-core-update.py`
exercises signed bundle delivery, cache reuse without the source payload,
corruption refusal and the minimum-version policy.

Call `ozmapack_runtime.capture(pack, trusted_tree, version=..., profile=...,
arch='x86_64', private_key=...)` on a stable operator-controlled source tree.
Distribute the resulting OzmaPack and retain its **new** generation separately.
The Ed25519 signature covers the prior generation, identity, file modes,
sizes and payload digests. Consumers must check `pack.verify(expected=head)`
and call `stage(pack, new_directory, at=head, public_key=..., version=...,
profile=..., arch='x86_64')` using an independently provisioned key. No
freshness or rollback policy is implied. The current implementation buffers
the payload in memory (4096 files, 256 MiB per file, 1 GiB total).

### AppImage staging

`stage_guest_image(pack, destination, generation=..., sha256=...,
architecture=..., max_bytes=...)` restores a non-executable copy into a
host-owned directory. It checks the generation, size budget and approved
digest before running the metadata inspector, then checks the architecture
and requires a regular `AppRun`. Publication refuses existing destinations.
The caller owns launch policy and cleanup. Inventory reports are never
authorization. The SDK does not run the AppImage.

## Offline signed Flatpak application import

On Linux with `ostree` (tested with 2024.5), use a local archive repository
and a separately enrolled GPG public keyring. Run as an unprivileged user in
a quota-limited worker with trusted executables on PATH. Obtain the exact
commit and ref from host policy independently of the distribution medium.

```sh
PYTHONPATH=python python3 -m ozma_sdk.ozmapack_flatpak REPO NEW.pack \
  --ref app/org.example.Viewer/x86_64/stable --commit "$COMMIT" --keyring enrolled.gpg
```

The importer requires a signed summary and signed current ref tip, verifies
local objects with `ostree pull --untrusted` in a fresh bare-user-only repo,
checks the exact commit and signed `xa.ref`, and captures a private checkout.
It checks the metadata name and declared runtime architecture before publishing
without overwrite. Retain stdout as the import report alongside the independently
trusted policy. Its keyring digest identifies the authorized set of repository
keys, not a specific upstream author. The report is not a signed credential.

This path accepts neither bundle files nor remote URLs. It does not enforce
repository freshness, retain OSTree signatures in the converted tree,
authorize execution or discover dependencies on the network. Supply `runtime_commit`
and `extension_commits` mapping full refs to commits. At most eight signed
extensions are admitted. Every nested extension declared by a selected extension
requires a pin. Cycles, conflicting parents and unresolved refs fail import.
Guest projection accepts only new destinations below `/app/extensions/`.
Without a runtime
pin `closure_verified` remains false. Run `PYTHONPATH=python python3 -m pytest conformance/suites/python/test_flatpak_import.py`
with `flatpak`, `ostree` and `gpg` installed for the signed repository fixture.

## Remaining verified import design

Keep a small foreign-source descriptor plus original image or tree-index
and provenance resources in an application release. The release member
limit makes mapping every file to a separate member unsuitable. Store:

* Snap: enrolled store, snap ID, publisher, architecture, revision, original
  blob length and SHA3-384, assertion chain, base, content providers and
  selected command. Verify [revision](https://documentation.ubuntu.com/core/reference/assertions/snap-revision/)
  and [declaration](https://documentation.ubuntu.com/core/reference/assertions/snap-declaration/)
  assertions before extraction. Preserve original bytes independently.
* Flatpak: enrolled remote, collection, full ref, authenticated OSTree commit,
  runtime and ordered [extension](https://docs.flatpak.org/en/latest/extension.html)
  commits. A [single-file bundle](https://docs.flatpak.org/en/latest/single-file-bundles.html)
  can omit dependencies. Never treat a `.flatpakref` as a verified payload.
* Both: importer version, immutable dependency set, execution requirements,
  target and independent Ozma release approval. Keep upstream identity
  separate from the converter's signature and from local installation IDs.

Apply [update](ozmapack-update.md) staging and recovery rules under a separate
application delegation. Require explicit migration and permission review on
changes, including Snap data epochs. Only one provider may refresh a given
installation. Keep the prior dependency set until recovery is no longer needed.
