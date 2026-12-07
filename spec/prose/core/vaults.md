# Vaults — draft 1

A vault is a first-class graph record: a store of secret material with a
location, a custodian and a set of operations. The
[vault graph schema](../../schemas/core/vault-v1.schema.json)
(`org.ozma.vault-graph/1`) describes vaults and the items they hold. Other
profiles refer to items by id; none of them carries the material.

| Record | Role | Examples |
|---|---|---|
| `vaults` | Where secrets are held, who holds the key that opens them, and what the vault can do. | Ozma controller key store, Vaultwarden, 1Password, HashiCorp Vault, OS keychain, HSM |
| `items` | One secret, by provider-native reference and revision, with the ways it may leave the vault. | ssh key, ssh CA, password, API token, TLS key, known-hosts entry |

## Vaults

`provider` names the implementation and `location` the graph node, service or
device that holds it. `custody.holder` says who holds the unlocking key:
`ozma` (an Ozma key store), `provider` (an external vault service) or `device`
(a keychain or HSM on one device). `custody.unlock` says how it is opened. Only
a device-held vault may declare `none`; a shared vault always needs an unlock.

`operations` lists what the vault can do: `list`, `metadata`, `sign` (use a
key without releasing it), `reveal` (release a value), `write`, `rotate` and
`export`. An item cannot be used in a way its vault does not support. Ozma
adopts an existing vault by describing it; adoption does not move its items.

## Items

`nativeRef` is the provider's own identifier, compared exactly and never
reinterpreted. `revision` identifies the version. A request pinned to a
revision that is not current is `unavailable`; a newer value is never
substituted. `publicPart` may hold a public key, fingerprint or host-key line.
A record that contains private keys, passwords, tokens or other secret values
is invalid.

`release` lists how the item may leave the vault:

* `sign-only`: the vault signs or decrypts with the key; the key never leaves.
* `secret`: the value is released once to the requesting component. Passwords
  and notes are always `secret`. The value never reaches logs, graph records
  or presentations.
* `public`: only `publicPart` is released. Host trust is always `public`.

## Use

Each use is a `vault.use` decision under [scoped access](scoped-access.md) for
the principal, the item, the release mode and the purpose (for example a
terminal transport). Access to a vault for one purpose does not admit
another. Admission and unlock are separate: an admitted use of a locked vault
returns `locked` and the vault id. An item that does not exist and an item the
caller may not use both return the same opaque `denied`; neither reveals the
item's existence or metadata. Outcomes never include material: `sign-only`
reports that the holder signed, `secret` that a value was released once.

Profiles that authenticate, such as [terminal](../profiles/terminal.md),
reference vault items by id. Ozma-issued credentials, for example ssh
certificates signed by an Ozma CA, are items in an Ozma vault.

## Runtime mapping (informative)

| Runtime | Mapping |
|---|---|
| `controller/key_store.py` | Master key with Argon2id password, BIP39 mnemonic or ephemeral unlock; HKDF purpose subkeys → an `ozma` vault with `custody.unlock` `password` or `mnemonic`. Subkeys are `sign-only`-style uses; no item list is published. |
| `controller/vaultwarden.py` | Hosted Vaultwarden with controller OIDC → a `vaultwarden` vault with `provider-session` unlock. Status and backup paths only; no item references or `vault.use` decisions. |
| `ozma-client/src/connect_key_store.rs` | Connect device keys in the OS credential store, failing closed → an `os-keystore` vault on the device. |

Reference semantics are in [`tools/vault_graph.py`](../../../tools/vault_graph.py),
tested by [`test_vault_graph.py`](../../../conformance/suites/core/test_vault_graph.py).
The graph round-trips byte-for-byte under the
[shared harness](../../../conformance/roundtrip/README.md) as `vault-graph/1`.
No runtime endpoint has been qualified against this draft.
