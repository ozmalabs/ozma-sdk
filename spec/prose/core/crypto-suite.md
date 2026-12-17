# Crypto suite and crypto policy, draft 1

Status: draft. Schema IDs: `org.ozma.crypto-suite/1` (algorithm registry and
signing domains) and `org.ozma.crypto-policy/1` (verifier and negotiation
policy). Registry revision 1 is [`../../crypto/algorithms-v1.json`](../../crypto/algorithms-v1.json);
the SDK default policy is [`../../crypto/policy-default-v1.json`](../../crypto/policy-default-v1.json).
Vectors: [`crypto-kat-v1.json`](../../../conformance/golden/crypto-kat-v1.json)
and [`crypto-policy-v1.json`](../../../conformance/golden/crypto-policy-v1.json).
Reference implementation: `rust/crates/ozma-crypto-suite`.

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## Purpose

Algorithms change. Ozma formats therefore name algorithms by registry ID,
bind that ID into the signed or negotiated bytes, and let a local policy
decide which IDs are acceptable. Replacing an algorithm is a registry entry,
a policy change and a provider, not a new wire format or a code change in
callers.

Three things stay separate:

| Concern | Defined by | Changes when |
|---|---|---|
| Which algorithms exist, with their encodings and sizes | Registry (`org.ozma.crypto-suite/1`) | An algorithm is added, or its status changes |
| Which of them a verifier or negotiator accepts | Policy (`org.ozma.crypto-policy/1`) | A deployment changes its requirements |
| Which code computes them | Providers (implementation) | A backend, HSM or KMS is swapped |

## Algorithm registry

Each entry has:

| Field | Meaning |
|---|---|
| `id` | Stable string ID: 1-64 bytes of `[a-z0-9.+-]`, starting with a letter or digit. Never reused. |
| `code` | Compact numeric code, unique in the registry. The high byte is the purpose block: signature `0x00xx`, kem `0x01xx`, aead `0x02xx`, hash `0x03xx`, kdf `0x04xx`, mac `0x05xx`, password-hash `0x06xx`. Code 0 is reserved. A signature code is also the one-byte suite value of the v2 framing, so `ed25519` is 1 and `ml-dsa-65` is 2, as in existing v2 envelopes. |
| `purpose` | `signature`, `kem`, `aead`, `hash`, `kdf`, `mac` or `password-hash`. An ID has one purpose. |
| `class` | `classical`, `post-quantum`, `hybrid` (a combination of the two, see `components`) or `symmetric` (hashes, AEADs, KDFs, MACs and password hashes at sizes not broken by a quantum computer). |
| `status` | `recommended`, `allowed`, `deprecated` or `forbidden`. |
| `transitions` | Scheduled status changes `{status, from}` (Unix seconds), each strictly later and stricter than the previous one. The status at time *t* is the last transition with `from <= t`, else `status`. |
| `sizes` | Byte sizes. Signature: `public_key`, `signature`, `seed`. KEM: `encapsulation_key`, `decapsulation_key`, `ciphertext`, `shared_secret`, optional `seed`. AEAD: `key`, `nonce`, `tag`. Hash and password hash: `output`. KDF: `output_max`, `prk`. MAC: `tag`, optional `key_min`. |
| `encoding` | Exact key, signature, ciphertext and seed encodings. |
| `aliases` | Exact spellings used by formats that predate the registry. See [Aliases](#aliases-and-existing-envelopes). |
| `components`, `construction` | For `hybrid` entries only: component IDs in encoding order and the construction (`ozma-composite-v1` or `x-wing`). |
| `references` | Normative sources. |

Revision 1 registers:

| Purpose | ID | Code | Class | Status | Notes |
|---|---|---|---|---|---|
| signature | `ed25519` | 1 | classical | allowed | Deprecated from 2030-01-01 (Ozma), forbidden from 2036-01-01 |
| signature | `ml-dsa-65` | 2 | post-quantum | recommended | Alias `ml-dsa-65-v1` |
| signature | `ml-dsa-44` | 3 | post-quantum | allowed | |
| signature | `ml-dsa-87` | 4 | post-quantum | recommended | |
| signature | `ecdsa-p256-sha256` | 5 | classical | allowed | `r \|\| s`, not DER; same schedule as Ed25519 |
| signature | `slh-dsa-sha2-128s` | 6 | post-quantum | allowed | Registered; no SDK implementation |
| signature | `ml-dsa-65+ed25519` | 7 | hybrid | recommended | Ozma composite v1 |
| kem | `x25519` | 256 | classical | allowed | Same schedule as Ed25519 |
| kem | `ml-kem-768` | 257 | post-quantum | recommended | |
| kem | `ml-kem-1024` | 258 | post-quantum | recommended | |
| kem | `x25519+ml-kem-768` | 259 | hybrid | recommended | X-Wing |
| aead | `xchacha20-poly1305` | 512 | symmetric | recommended | |
| aead | `chacha20-poly1305` | 513 | symmetric | allowed | 96-bit nonce |
| aead | `aes-256-gcm` | 514 | symmetric | recommended | |
| hash | `sha-256`, `sha-384`, `sha-512` | 768-770 | symmetric | recommended | |
| hash | `blake3` | 771 | symmetric | allowed | Not NIST-approved; content IDs |
| kdf | `hkdf-sha256`, `hkdf-sha384` | 1024-1025 | symmetric | recommended | |
| mac | `hmac-sha256` | 1280 | symmetric | recommended | |
| password-hash | `argon2id` | 1536 | symmetric | recommended | Registered; no SDK implementation |

The forbidden date for classical-only signatures and key exchange follows
NIST IR 8547 (initial public draft, Tables 2 and 4: 128-bit ECDSA, EdDSA and
ECDH disallowed after 2035). The 2030 deprecation is an Ozma choice: from then
on, continued use needs an explicit, bounded legacy opt-in in policy.

A registry document is local configuration. Verifiers MUST reject a registry
document that fails the schema or the cross-entry rules: unique IDs, aliases
and codes; codes inside their purpose block; transitions ordered; hybrid
components registered, of the same purpose, not themselves hybrid, and
including both a classical and a post-quantum component; composite sizes
equal to the sum of the component sizes; and each signing-domain string
belonging to one signing domain.

A registry entry without an installed implementation MUST report the
algorithm as unavailable. It MUST NOT be treated as verified, encrypted or
derived.

### Aliases and existing envelopes

`aliases` lists exact spellings that existing formats already sign over. A
format that used an alias keeps emitting that exact spelling; the alias maps
to the canonical ID by exact string match, never by key or signature length.
New formats, signature sets and policies MUST use canonical IDs. A policy
naming an alias is rejected.

| Spelling in use | Canonical ID | Suite byte | Used by |
|---|---|---|---|
| `ed25519` | `ed25519` | 1 | Component release/catalog and device-update v2 envelopes |
| `ml-dsa-65-v1` | `ml-dsa-65` | 2 | The same Ozma envelopes; Ozmad core generation v2, trial outcome v2, portable-app manifest v3, slot staging and `OZMA_CORE_GENERATION_ALGORITHM` |

Ozmad's Ed25519 v1 paths carry no algorithm field and no suite byte; their
format version implies Ed25519 and is not an alias.

### Composite signature `ml-dsa-65+ed25519` (`ozma-composite-v1`)

- Public key: `pk_ML-DSA-65 (1952) || pk_Ed25519 (32)`, 1984 bytes.
- Signature: `sig_ML-DSA-65 (3309) || sig_Ed25519 (64)`, 3373 bytes.
- Seed: `seed_ML-DSA-65 (32) || seed_Ed25519 (32)`.
- Components are concatenated in ID order (left to right in the ID).
- Each component signs
  `M' = "ozma-composite-signature-v1" || 0x00 || u32be(len(id)) || id || M`,
  where `id` is the composite ID and `M` the message given to the composite.
- Verification succeeds only if every component verifies over `M'`.

Binding the composite ID into `M'` means a component signature lifted out of
a composite does not verify as a stand-alone `ml-dsa-65` or `ed25519`
signature over `M`. This is not the IETF LAMPS composite encoding
(draft-ietf-lamps-pq-composite-sigs), which passes an ML-DSA context string
that current providers do not expose. A later registry entry can add that
encoding under its own ID.

### Hybrid KEM `x25519+ml-kem-768` (X-Wing)

Encodings and the combiner follow draft-connolly-cfrg-xwing-kem-11:
encapsulation key `pk_M || pk_X` (1216 bytes), ciphertext `ct_M || ct_X`
(1120 bytes), shared secret
`SHA3-256(ss_M || ss_X || ct_X || pk_X || 5c2e2f2f5e5c)`. The registered
decapsulation key is the expanded form `dk_M (FIPS 203, 2400) || sk_X || pk_X`
(2464 bytes); the 32-byte X-Wing seed is the optional `seed`. Components are
listed in encoding order (`ml-kem-768`, then `x25519`). Ozma rejects an
all-zero X25519 output in the component, so a low-order `ct_X` fails
decapsulation instead of producing a key. TLS negotiates the separate
`X25519MLKEM768` group; that is not this ID.

## Key identity

A trusted public key is identified by the pair `(algorithm, key_id)`.

- `key_id` is 1-128 bytes of ASCII letters, digits, `-`, `_` and `.`.
- A key is trusted for exactly one algorithm. A key trusted for a composite
  is not trusted for either component, and a key trusted for `ed25519` is not
  trusted for `ml-dsa-65`, even under the same `key_id`.
- The algorithm comes from the trust record and the signed envelope, never
  from key or signature length.
- A trust record MAY carry `not_before` and `not_after` (Unix seconds,
  `not_before <= now < not_after`) for planned rotation.
- A format MAY require key IDs to be unique across algorithms within its
  trust store (component distribution does).

The algorithm-tagged public key shape is
`$defs/public_key` in the crypto-suite schema.

## Signing domains

A signing domain is a trust boundary. Each has its own trust store and its
own policy, and a key configured in one domain MUST NOT be consulted for any
other. The domain string is part of every signed message, so a signature made
for one domain does not verify in another, even with the same key.

| Signing domain | Owner | Domain strings | Framing |
|---|---|---|---|
| `component-distribution` | Ozma | `ozma-component-release-v2`, `ozma-component-catalog-v2`; legacy `ozma-component-release-v1\0`, `ozma-component-catalog-v1\0` | `suite-byte-v2`; legacy `legacy-concat-v1` |
| `device-update-contract` | Ozma | `ozma-device-update-v2`; legacy `ozma-device-update-v1\0` | `suite-byte-v2`; legacy `legacy-concat-v1` |
| `portable-app-publisher` | OzmaOS | `OZMAOS-PORTABLE-APP-MANIFEST\0v3\0` (ML-DSA-65); legacy `ozma-portable-app-manifest-v1\0`, `-v2\0` (Ed25519) | `ozmaos-profile` |
| `core-generation` | OzmaOS | `OZMAOS-CORE-GENERATION\0v2\0` (ML-DSA-65); legacy `\0v1\0` (Ed25519) | `ozmaos-profile` |
| `trial-outcome` | OzmaOS | `OZMAOS-TRIAL-OUTCOME\0v2\0` (ML-DSA-65); legacy `\0v1\0` (Ed25519) | `ozmaos-profile` |
| `controller-capability` | Ozma | `ozma-controller-capability-v1` | `algorithm-id-v1` |

Release publishers and controller capabilities are separate domains: there
is no implicit trust transfer between them.

### A6 OzmaOS cross-consumer profile boundary

The candidate has shared signed-byte fixtures only for the three profiles
whose codecs are implemented by both the SDK verifier and OzmaOS:

| SDK signing domain | OzmaOS profile | Shared fixture |
|---|---|---|
| `portable-app-publisher` | `portable-app-manifest-v3` | `portable-app-publisher-ml-dsa-65-v3.json` |
| `core-generation` | `core-generation-v2` | `core-generation-ml-dsa-65-v2.json` |
| `trial-outcome` | `core-trial-outcome-v2` | `trial-outcome-ml-dsa-65-v2.json` |

Each fixture contains a real OzmaOS ML-DSA-65 signature. The OzmaOS verifier
accepts it, and the SDK tests verify the same framed bytes with the SDK
provider. The SDK tests also substitute each of the other two profile domain
prefixes and confirm all six directed wrong-domain verifications fail.

The other three SDK domains are not OzmaOS wire profiles in this candidate:
`component-distribution` uses `suite-byte-v2`, `device-update-contract` uses
`suite-byte-v2`, and `controller-capability` uses `algorithm-id-v1`. OzmaOS
generation, trial, and portable-app signatures use owner-defined
`ozmaos-profile` framing. Matching the ML-DSA-65 identifier or suite byte does
not make these messages interchangeable. The SDK-only test
`a6_sdk_only_domains` exercises real ML-DSA signatures for those three domain
families and rejects each signature under the other SDK domain strings. A
future consumer that implements any of these profiles needs its own reviewed
canonical-byte fixture before cross-consumer interoperability is claimed.

These are unpublished SDK candidate fixtures; they do not change either
consumer pin. This review excludes enrollment, membership, revocation, status,
and peer-wire formats.

### Framings

`lp(x)` is `u32be(len(x)) || x`.

- `suite-byte-v2`: `domain || 0x00 || suite || lp(key_id) || payload`. The
  suite byte is the signature algorithm's code. Payload is the format's
  canonical JSON (for component envelopes: compact `serde_json` in struct
  field order). Unchanged from the existing schema 2 envelopes.
- `algorithm-id-v1`: `domain || 0x00 || lp(algorithm_id) || lp(key_id) || payload`.
  Recommended for new formats. Payload SHOULD be RFC 8785 canonical JSON.
  Implementations that only handle integers MUST refuse non-integer numbers
  and integers outside +/-(2^53 - 1) rather than risk a mismatch.
- `legacy-concat-v1`: `domain-with-NUL || payload`, Ed25519 only, accepted
  only with an explicit legacy opt-in.
- `ozmaos-profile`: the OzmaOS formats bind version, domain, suite byte,
  key ID, profile ID and the artifact digest in their own layouts. This
  specification records their domains and algorithm mapping; the codecs stay
  with OzmaOS.

## Signature sets

A signature set is an array of `{algorithm, key_id, signature}` entries
(signature in lowercase hexadecimal) over one payload. Each entry signs the
format's framed message with its own `algorithm` and `key_id`, so every
signature commits to its algorithm. Adding or removing an entry does not
invalidate the others; the verifier's policy decides what is enough.

Evaluation at time `now`:

1. **Reject the set** if it is empty, exceeds the format's limit (at most 16),
   has an entry with an invalid algorithm ID or key ID, repeats an
   `(algorithm, key_id)` pair, uses an alias spelling, names a registered
   non-signature algorithm, has a signature whose length differs from the
   registered size, or uses an algorithm that is forbidden (by the registry
   at `now`, or by the policy's `forbidden` list).
2. **Ignore an entry** (it does not count, and does not reject the set) if
   its algorithm is unknown to the verifier's registry; not in `allowed`;
   outside its policy window; deprecated at `now` without a current legacy
   opt-in; not carried by the signing-domain format; unavailable from the
   installed providers; or its `(algorithm, key_id)` is not trusted in this
   signing domain, is outside its key validity window, or the signature does
   not verify.
3. **Apply the rule** to the counted entries:

| Rule | Met when |
|---|---|
| `{"kind": "any"}` | At least one entry counts (default). |
| `{"kind": "all"}` | At least one entry counts and no entry is ignored. |
| `{"kind": "threshold", "count": n}` | At least `n` distinct trusted keys count. |
| `{"kind": "all-of", "algorithms": [...]}` | For every listed algorithm, an entry with that algorithm counts. |
| `{"kind": "hybrid-required"}` | A `hybrid` entry counts, or a `post-quantum` and a `classical` entry both count. |

A verifier MUST check the set before it acts on any other field of the signed
document, and MUST re-evaluate the set under the current registry, policy and
trust store when it reopens a stored document (journal, cache or catalog).
A stored verification result does not survive a policy or trust change.

### Key rotation

During an overlap window the publisher signs with the old and the new key.
Verifiers that trust either key accept under `any`; a verifier can require
both with `threshold` 2. Ending the window is a trust-store change: give the
old key a `not_after`, or remove it. Revocation is a trust-store change too.

### Algorithm migration

To move from algorithm A to B: register B; add B to verifier policies (older
verifiers ignore B signatures they do not know); sign with A and B; switch
verifiers to require B (`all-of` or `hybrid-required`, or drop A from
`allowed`); then stop signing with A. Because entries for unknown or
disallowed algorithms are ignored, the steps can roll out in any order
without breaking verifiers that have not moved yet. A downgrade attack that
strips the B signature fails at verifiers that already require B.

## Policy

A policy document (`org.ozma.crypto-policy/1`):

| Field | Meaning |
|---|---|
| `schema` | Optional; `org.ozma.crypto-policy/1`. |
| `policy_id`, `revision`, `description` | Optional identification. |
| `domain` | Optional signing domain the policy is scoped to; refused for other domains. |
| `allowed` | Required. Canonical IDs of any purpose. Order within a purpose is local preference, most preferred first. |
| `rule` | Signature-set rule (default `any`). |
| `forbidden` | IDs this policy refuses outright. An allowed ID cannot also be forbidden. |
| `windows` | `{algorithm, not_before?, not_after?}`: planned introduction or retirement of an allowed algorithm. |
| `legacy` | `{algorithm, not_after, reason}`: bounded permission to keep using an algorithm the registry deprecates. Absent by default. |

Loading MUST fail for an unregistered or alias ID, a duplicate, an ID
currently forbidden by the registry in `allowed`, an ID in both `allowed` and
`forbidden`, a bad window, a legacy opt-in for an algorithm that is not
allowed or never deprecated, a `threshold` below 1, an `all-of` naming an
algorithm that is not an allowed signature algorithm, and a `hybrid-required`
rule that the allowed signature algorithms cannot satisfy.

The minimal policy `{"allowed": ["ml-dsa-65"], "rule": {"kind": "any"}}` is a
valid document; the controller capability contract uses it as its default.

Formats that carry their own legacy format opt-in (for example the component
`allow_legacy_v1` switch) still apply the policy to the legacy algorithm.

## Negotiation

For interactive protocols (key exchange, AEAD selection):

1. The initiator offers the IDs its policy allows for the purpose, usable at
   `now` and implemented locally, in its preference order (at most 64,
   no duplicates, syntactically valid).
2. The responder selects the first ID in **its own** preference order that
   the initiator offered. Unknown offered IDs are ignored. Malformed or
   duplicate offers are refused.
3. If nothing is acceptable to both, the responder refuses. It MUST NOT fall
   back to an algorithm below its policy.
4. The initiator accepts the selection only if it offered it and it is still
   acceptable under its own policy.
5. Both sides bind the result into their authenticated transcript (or the
   signed handshake message):
   `"ozma-crypto-negotiation-v1" || 0x00 || lp(purpose) || u32be(n) || lp(offer_1) ... lp(offer_n) || lp(selected)`,
   with the initiator's offers exactly as sent. A stripped or reordered offer
   changes the transcript, so a downgrade is detected when the transcript is
   authenticated.

Protocols with their own negotiation (TLS 1.3, WireGuard, SSH, WebRTC) keep
it. A policy constrains which of their suites a deployment enables; it does
not redefine their wire algorithms.

## Providers

Implementations register per algorithm ID and purpose. Callers look up by ID
and never name a backend. Every operation checks the registered sizes before
calling a provider. A deployment can replace a provider (for example route
signing through an HSM, KMS or TPM), remove one, or add a backend, without
changing formats. External signers return signatures over the exact message;
the reference adapter verifies each returned signature against the configured
public key before releasing it.

## Out of scope

This draft does not change, and the registry does not describe, the formats
of: OzmaOS enrollment, membership credentials, enrollment revocation and
revocation anchors, node identity proofs, status evidence and other peer
wire formats; mesh PKI X.509 and revocation feeds; TLS, WebTransport,
WireGuard, SSH and TURN/STUN profiles; controller password records, key
store blobs and session tokens. Those keep their current algorithms and
versioning until each is reviewed with its peers.

## Conformance

- `conformance/golden/crypto-kat-v1.json`: published known-answer vectors
  (RFC 8032, FIPS 204 and FIPS 203 via NIST ACVP, RFC 7748, RFC 6979,
  RFC 8439, draft-irtf-cfrg-xchacha-03, draft-connolly-cfrg-xwing-kem-11,
  RFC 5869, RFC 4231, FIPS 180-4, BLAKE3, Wycheproof), plus labelled
  Ozma-generated composite and expanded X-Wing key values.
- `conformance/golden/crypto-policy-v1.json`: signature-set, negotiation,
  framing, RFC 8785 and policy-document cases, using a mock signature scheme
  so the cases test policy rather than primitives.
- `conformance/suites/core/test_crypto_suite.py` validates the registry and
  policy schemas and evaluates the policy vectors with an independent oracle;
  the Rust crate runs the same vectors and the KATs on each backend.
