# OzmaPack Snap byte import

`import_snap` is an offline byte-preserving admission path. It requires a detached
OpenPGP signature, an operator-supplied isolated keyring, and a mandatory exact
signer fingerprint pin. `gpgv` authenticates the bytes before import. The adapter
uses `unsquashfs` only to validate the SquashFS and read bounded `meta/snap.yaml`;
it never mounts, executes, or installs the Snap. The result is an inert OzmaPack
resource with inventory declarations and no grants.

The signature proves only that the pinned key signed these exact bytes. This
offline process makes no Snap Store lookup and asserts nothing about Store
publication, publisher identity, channel, revision, review, revocation, or current
trust status. Operators are responsible for obtaining and pinning the key through
their own trusted process. Snap metadata and architecture are untrusted package
declarations, not runtime validation. No execution or compatibility guarantee is
made.

`import_store_snap` accepts a local Store assertion stream and independently
pinned name and Snap ID. It uses the [snapd helper](../../tools/snap-assertions/README.md)
to check the assertion chain, revision digest, size and declaration before
inspecting the same staged bytes. The `store` result identifies the verified
revision and publisher account. This second path also produces an inert pack.
