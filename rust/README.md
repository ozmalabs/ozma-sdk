# Ozma SDK Rust crates

MIT-licensed Rust crates shared by the Ozma runtime (`ozmalabs/ozma`) and
OzmaOS (`ozmaos`). Both repositories depend on these crates instead of on each
other (controller migration plan, decisions D3 and D4).

| Crate | Contents |
|---|---|
| `ozma-broker-contracts` | Local broker wire values: `BrokerRequest` and its validation, `StrictJson` (rejects duplicate object keys at every depth), `Operation`, `BrokerFault`, `PeerCredentials`, the `RequestAuthorizer` and `RequestHandler` traits and `AuthorizedRequestContext`. `PROTOCOL_VERSION` 1, 64 KiB `MAX_FRAME_BYTES`. `#![forbid(unsafe_code)]`. |
| `ozma-peer-credentials` | `peer_credentials(fd)`: kernel-derived pid/uid/gid of a Unix-domain socket peer. Linux uses `SO_PEERCRED`; macOS uses `getpeereid` plus `LOCAL_PEERPID`; other Unix targets return `ErrorKind::Unsupported`. Unix only. |
| `ozma-component-signing` | Signature profiles (`ml-dsa-65-v1`, `ed25519`), the algorithm-tagged `SigningTrustStore`, the v2 signing message, `ComponentManifest`, and signed component release and catalog envelopes with verification and artifact digest checks. |

## Provenance

The crates were copied from these sources. Behaviour and wire formats are
unchanged; the differences are listed below.

| Crate | Source | Commit |
|---|---|---|
| `ozma-broker-contracts` | `ozmaos/contracts/broker` (`ozmaos-broker-contracts`) | `8fbc3f4d8ac38e9303196067f229752c7b9cfc47` |
| `ozma-peer-credentials` | `ozmaos/platform/unix-peer-credentials` (`ozmaos-unix-peer-credentials`) | `8fbc3f4d8ac38e9303196067f229752c7b9cfc47` |
| `ozma-component-signing` | `ozma/ozma-component/src/{signing,manifest,distribution}.rs` | `d6e7d653728b6174a34d6c07e556f8682bbe3425` |

Changes from the sources:

- Crate names lose the `ozmaos-` prefix. `ozma-peer-credentials` imports
  `ozma_broker_contracts::PeerCredentials`.
- `ozma-component-signing` does not depend on `ozma-crypto`, because the SDK
  never depends on AGPL runtime code. Ed25519 verification calls
  `ed25519-dalek` directly, with the same checks as
  `ozma_crypto::IdentityKeyPair::verify`. The Ed25519 `sign` and
  `sign_legacy_v1` constructors take any `Ed25519Signer`. That trait is
  implemented for `ed25519_dalek::SigningKey`; the runtime can implement it
  for `IdentityKeyPair`.
- `validate_component_id` is public so the runtime registry can keep using it.
- Not included: the component registry, the `libloading` dynamic driver,
  `CORE_ABI_VERSION`/`CORE_VERSION`, `update_contract.rs` and the signing
  binaries. They stay in `ozma-component`.
- `tests/component_signing.rs` reuses the manifest fixtures from
  `ozma-component/tests/component_lifecycle.rs`. The rest of that suite tests
  the registry and C ABI, so it stays in the runtime.

Dependency floors match the source lock files: `serde_json` 1.0.149,
`semver` 1.0.28, `sha2` 0.10.9, `thiserror` 1.0.69, `aws-lc-rs` 1.19
(`aws-lc-sys` feature only), `ed25519-dalek` 2.1.1 and `libc` 0.2.191.

## Build

Requires Rust 1.88 or later.

```bash
cd rust
cargo build
cargo test
cargo clippy --all-targets -- -D warnings
```
