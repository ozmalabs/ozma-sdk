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
(a keychain or HSM on one device). `custody.unlock` says how it is opened.
The holder follows from the provider: `os-keystore` and `hsm` are `device`,
`ozma` is `ozma` (unlocked by `password`, `mnemonic` or `ephemeral`), and
external vault services are `provider`. Only a
device-held vault may declare `none`. `ephemeral` is an Ozma store whose key
exists only in memory and is replaced, with everything it protects, on
restart. Every other vault needs an unlock.

`operations` lists what the vault can do: `list`, `metadata`, `sign` (use a
key without releasing it), `reveal` (release a value), `write`, `rotate` and
`export`. An item cannot be used in a way its vault does not support. Ozma
adopts an existing vault by describing it; adoption does not move its items.

## Items

`nativeRef` is the provider's own identifier, compared exactly and never
reinterpreted; one native item has one record per vault. `revision`
identifies the version. A request pinned to a revision that is not current is
`unavailable`; a newer value is never substituted. `revision`, `location` and
the graph `revision` are bounded identifiers: at most 128 characters, no
whitespace.

`publicPart` is required whenever `public` is listed. Its form depends on the
item kind:

| Kind | `publicPart` form |
|---|---|
| `ssh-key`, `ssh-certificate-authority` | OpenSSH public-key line (type, key, optional comment without spaces) or `SHA256:` fingerprint. `authorized_keys` options are not represented. |
| `host-trust` | `known_hosts` line (optional `@cert-authority` or `@revoked` marker, plain or hashed host field, key, optional comment) or fingerprint |
| other kinds | `SHA256:` fingerprint only |

Supported key types are `ssh-ed25519`, `ssh-rsa`, `ecdsa-sha2-nistp256/384/521`
and the `sk-` security-key forms of ed25519 and ecdsa-nistp256. OpenSSH
certificate lines (`*-cert-v01@openssh.com`) are not supported in this draft;
describe the signing CA as a `ssh-certificate-authority` item instead.

Labels are short identifiers. Items have no `extensions`; vault and graph
`extensions` hold numbers, booleans, null and identifier-shaped strings, so
free-text strings cannot be represented there. Extensions are not a
confidentiality boundary: numbers and identifier strings can still encode
data, so a producer must not place secret values in them.

A record must not contain private keys, passwords, tokens or other secret
values. The schema's bounded fields reduce where such values can appear, and
the key-blob rules below limit `publicPart` to public-key structure and size.
Neither can tell a public value from a secret of the same size: an ed25519
key field holds any 32 bytes, the size of a private seed, and an RSA modulus
can carry arbitrary bytes. The producer remains responsible for keeping
secrets out of every record. The reference tool also scans every string for
well-known secret formats; that scan is a lint and cannot prove a record is
free of secrets.

`release` lists how the item may leave the vault:

* `sign-only`: the vault signs or decrypts with the key; the key never leaves.
* `secret`: the value is released once to the requesting component. It never
  reaches logs, graph records or presentations.
* `public`: only `publicPart` is released.

| Kind | Release modes allowed |
|---|---|
| `ssh-key`, `ssh-certificate-authority`, `tls-key`, `wrapped-key` | `sign-only`, `public` |
| `password`, `token`, `api-key`, `note` | `secret` |
| `host-trust` | `public` |

Private keys are never `secret`. Moving a key between vaults is an export by
the vault's own tooling and is outside this draft.

## Rules beyond the schema

A consumer must also reject a graph in which: an id repeats; an item names a
vault that is not in the graph; a vault lists one native item twice; or an
item's release mode needs a vault operation the vault does not list (`sign`
for `sign-only`, `reveal` for `secret`, `metadata` for `public`).

It must also decode every `publicPart` key and reject it unless the base64
blob is exactly a public key of the named type: the encoded type matches the
name, the fields have the lengths that type defines (a 32-byte ed25519 key, an
uncompressed point of the named curve's length (on-curve validity is not
checked), an RSA exponent and modulus of at least
2048 bits, an `ssh:` application for security keys), and no bytes follow.
A prefix that decodes correctly does not make the rest public. The SDK
round-trip reference applies these rules on import and export.

## Key advisories

A consumer must report advisories for every key-bearing item (`ssh-key`,
`ssh-certificate-authority`, `host-trust`) of a valid graph. Advisories are
warnings: they never reject, alter or reorder a graph, so adoption and the
round trip are unaffected. Each advisory names the item, a code and, where
known, the algorithm.

| Code | When | Basis |
|---|---|---|
| `quantum-vulnerable` | Every supported key type. RSA, ECDSA and EdDSA are all broken by a cryptographically relevant quantum computer; a larger key does not help. | [NSA PQC advisory, 2 Dec 2026](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/) (quoted in [this compliance summary](https://www.cipher.law/research/cnsa-2-0-requirements-timeline-compliance)); [CNSA 2.0 FAQ](https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/0/CSI_CNSA_2.0_FAQ_.PDF); NIST IR 8547 (112-bit classical signatures such as RSA-2048 deprecated after 2030; all classical signatures disallowed after 2035) |
| `below-cnsa-1` | Also outside the CNSA 1.0 classical suite: any ECDSA curve other than P-384 (P-256, `sk-ecdsa` P-256 and P-521), Ed25519 (including `sk-ssh-ed25519`), or RSA below 3072 bits. Only P-384 and RSA 3072 or more avoid this code. | CNSA 1.0 (CNSSP 15) specifies ECDSA P-384 and RSA 3072 or more |
| `algorithm-unknown` | The algorithm cannot be determined: `publicPart` is absent or is a `SHA256:` fingerprint. | Unknown is not reported as safe |

No key type in this draft is quantum-resistant, so every key with a known
algorithm gets `quantum-vulnerable`.

**Declared gap: hybrid post-quantum SSH keys.** OpenSSH 10.6 enables
`ssh-mldsa44-ed25519` for host and user keys, and 10.6p2 allows it for CA
signatures. OpenSSH development added `ssh-mldsa87-p384` on 5 Dec 2026, not
enabled by default and not in a release. Both follow IETF drafts whose
encodings may still change. This draft cannot check that such a blob holds
only public fields, so a `publicPart` with these types, or with any
`*-cert-v01@openssh.com` certificate type, is rejected. Graph
validation reports a schema error; `check_public_part` names the type. A vault holding such a key cannot round-trip its key line through
this profile. It can record the key's `SHA256:` fingerprint instead; the item
then gets `algorithm-unknown`. A later revision will check these encodings and
accept them without the `quantum-vulnerable` code. CNSA 2.0 requires ML-DSA-87,
so an `ssh-mldsa44-ed25519` key will still be reported as below CNSA 2.0.

Policies that must refuse classical keys do
so through a `vault.use` control, not by rejecting the graph.

## Use

Each use is a `vault.use` decision under [scoped access](scoped-access.md) for
the principal, the item, the release mode and the purpose (for example a
terminal transport). Admission for one mode or purpose does not admit
another. A request whose item, purpose or pinned revision is not a string, or
without a known mode and a nonempty purpose, is malformed.

Checks run in this order:

1. **Admission.** An item that does not exist, a request not admitted for
   that item, mode and purpose, and a mode the item does not allow all return
   the same opaque `denied`. None reveals the item's existence, metadata or
   release modes.
2. **Lock.** An admitted use of a locked vault returns `locked` and the vault id.
3. **Revision.** A pinned revision that is not current returns `unavailable`.

Outcomes never include material: `sign-only` reports that the holder signed,
`secret` that a value was released once.

Profiles that authenticate, such as [terminal](../profiles/terminal.md),
reference vault items by id. Ozma-issued credentials, for example ssh
certificates signed by an Ozma CA, are items in an Ozma vault.

## Runtime mapping (informative)

| Runtime | Mapping |
|---|---|
| `controller/key_store.py` | Partial. Methods `password` (Argon2id), `export` (BIP39 mnemonic) and `none` (ephemeral, regenerated on start) → an `ozma` vault with `custody.unlock` `password`, `mnemonic` or `ephemeral`. HKDF purpose subkeys are used in place; no item list or `vault.use` decisions are published. |
| `controller/vaultwarden.py` | Partial. Hosts a Vaultwarden server with controller OIDC. Items are encrypted on the client, so the controller cannot sign or reveal them. The usable vault is a `vaultwarden` vault located at a client (as in the fixture), with `provider-session` unlock. No item references are published. |
| `ozma-client/src/connect_key_store.rs` | Connect device keys in the OS credential store, failing closed → an `os-keystore` vault on the device. |

Reference semantics, including `advisories`, are in [`tools/vault_graph.py`](../../../tools/vault_graph.py),
tested by [`test_vault_graph.py`](../../../conformance/suites/core/test_vault_graph.py).
The graph round-trips byte-for-byte under the
[shared harness](../../../conformance/roundtrip/README.md) as `vault-graph/1`.
No runtime endpoint has been qualified against this draft.
