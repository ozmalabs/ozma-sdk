# Snap and Flatpak inventory for OzmaPack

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
repository freshness, retain OSTree signatures in the converted tree, fetch
runtime or extension commits, or authorize execution. `closure_verified` stays
false. Run `PYTHONPATH=python python3 -m pytest conformance/suites/python/test_flatpak_import.py`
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
