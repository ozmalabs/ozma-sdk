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

## Verified import design (pending)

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
