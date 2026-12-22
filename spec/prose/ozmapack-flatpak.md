# OzmaPack Flatpak import

The offline Flatpak importer admits an application only after checking its
approved full ref, pinned OSTree commit and enrolled signing keys. The default
import inventories the application and records its declared runtime; it does
not claim that the runtime is present or verified.

Hosts may opt in to runtime closure by supplying a pinned `runtime_commit`.
The importer resolves the runtime ref from the signed application metadata,
requires the runtime architecture to match the application ref, and pulls and
checks out that exact runtime commit from the same signed source. A missing
ref, mismatched commit/ref, incompatible architecture or invalid signature
rejects the import. The runtime is staged inertly alongside the application;
it is not installed, executed or activated. Successful opted-in imports set
`closure_verified` and record the runtime ref and commit.

This is a single declared runtime closure, not recursive dependency resolution.
It does not establish publisher trust beyond the host-provided keyring, prove
that runtime code is safe, or provide Flatpak installation, sandboxing, updates
or activation. Without `runtime_commit`, runtime closure remains unverified.

Hosts may additionally pass `extension_commits`, a mapping from each full
`runtime/NAME/ARCH/BRANCH` extension ref to its exact pinned OSTree commit. Each
extension must be declared by an `[Extension NAME]` group in enrolled signed
application or pinned runtime metadata, match the application's architecture,
identify that owner in `[ExtensionOf] ref`, use the declared `version` or owner branch,
and pass the same enrolled signature, ref and pin checks. The verified extension
is stored as an inert nested OzmaPack snapshot. Undeclared extensions are rejected;
an empty or omitted mapping opts out of extension resolution.
