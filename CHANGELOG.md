# SDK reference changelog

## Unreleased

- Add draft application, interaction and presentation hints, WebMCP and
  HTTP/SSE bindings, Ozagia console fixtures and Rust wire types.
- **Breaking (draft):** service dispatch session/principal leases require
  qualified `{mesh,id}` scopes. Preserve mesh strings and exclusive instance
  IDs. Upgrade bare IDs only with authoritative mesh evidence.
- Resolve the packaged storage schema offline, index native service revisions,
  refuse explicit scalar-only tasks without an adapter and serialize reference
  replay updates per slot. Omitted effects no longer imply read-only WebMCP
  hints or an effect-free lost HTTP response.

- Add a draft instruction map schema (`ozagia.instruction_map.v0`) with strict
  and proposal modes, checked against Ozagia's validator and corpus.
- Add draft C1 planning, admission and effective feedback, and a live
  instance/window/presentation identity companion to Application Graph v1.
- Add conformance for graph Control, direct-owner incident response, and
  scoped Home Assistant observation; add experimental Network IR flow evidence
  for two fixture-backed providers.
- Add a versioned OpenAPI projection of reviewed controller HTTP operations,
  a world-frame spatial sampling draft, and a bidirectional MQTT lighting draft
  with an optional Mosquitto loopback check.
- Add the Python SDK for graph-only inference and repository context.
- **Breaking (draft):** repository context now requires pinned loopback HTTPS
  and a repository identity. The client validates the certificate before
  sending a grant and checks the checkout identity in successful responses.
- **Breaking (draft):** HAL CAN sends require the `extended` frame-format flag;
  standard identifiers and filters are limited to 11 bits. Display scripts
  require a sandbox even when `executable` is absent.
- **Breaking (draft):** Git Graph reports `invalid_ref` for malformed ref
  names and `not_found` for hidden or absent refs and objects. It adds
  `lookupBranchReceipt` and requires `unknown` for incomplete merge-base results.
- Mark the legacy OTA and UDP HID protocols historical. Specify OTA release
  authority and rollback protection, and disallow classical fallback when a
  session or link requires hybrid QUIC.

- The TypeScript package declares `@bufbuild/protobuf` as a peer dependency
  so consumers and generated bindings share a compatible runtime. The next
  package snapshot is `0.1.0-dev.13`; no release tag is created here.
- Add offline OzmaFS regression cases for replay, cursor scope, and pinned
  versus following reads. These do not qualify an OzmaOS storage provider.

- **Breaking (draft):** the mapping bootstrap rendezvous selector is now
  `org.ozma.mapping-bootstrap/1`, replacing `ozma.mapping-bootstrap/1` from
  0.1.0-dev.12. Peers advertising the old selector do not match.
- Add draft BPF frame mapping `org.ozma.bpf-frame-mapping/1`: binary
  descriptor encoding, codec ABI revision 1 (`spec/abi/ozma_codec_v1.h`) and
  key schedule `01`, with descriptor and key-schedule vectors. Handle-consuming
  operations consume unconditionally (Linux kfunc release semantics); map
  helpers are allowed; retention requires a `flush` program; per-stream flow
  control, stream-number parity, a bounded ordered-stream send queue and a
  forgery limit are defined. `ozma_deliver` takes its destination as a struct
  (BPF calls take at most five arguments); `ozma_payload_consume` and an
  `encode` result of `OZMA_EBUSY` give the codec backpressure; key schedule
  `01` fixes the attachment secret as a TLS/QUIC exporter; map helper results
  and preallocation are pinned. CI compiles a codec that calls every operation.
  No reference codec, carrier-octet vectors or host qualification yet.

- BPF frame mapping follow-up: a Distribution section separates descriptor
  admission (signed allow-list of keys) from descriptor octets (any store,
  checked against the key before parsing); no descriptor transfer in
  revision 1. Local object size limit; `org.ozma.*` edge contracts must be
  registered; the edge contract fixes the idle timeout and keepalive;
  `OZMA_P_REASSEMBLY_FREE` is receive-only with a separate send-queue bound;
  `ozma_flow_param` flow argument and errors defined; error-code sign
  conventions stated.

## 0.1.0-dev.12

- Fix schema acceptance of valid CMSIS-SVD imports, non-executable widget
  assets and blocked or unknown firmware transitions without a method.
- Check protobuf compatibility in SDK CI against every release tag.
- Require native-state fidelity across IR profiles with a shared round-trip
  suite, including reject-rather-than-drop vectors. Resolve registry schema
  identifiers offline.
- Add draft scoped access records and an offline Graph/LDIF directory IR.
- Add draft device characterization (displays, projectors, per-port
  capability), terminal graph, vaults with key advisories, service catalog,
  software inventory, device-management intent, service dispatch and boot
  integrity evidence profiles.

Qualification covers schema and contract fixtures, round-trip and synthetic
decision vectors, examples, language tests and generated bindings. Live
directory tenants, device-management providers, attestation verifiers and
provider hardware are outside the qualification of this tag. The TypeScript
package follows the SDK release version.

## 0.1.0-dev.11

- Add draft native service contracts, Contract IR, resource adoption, and
  portable app runtime envelopes. Adoption assessments bind to path content;
  use `adoptionPathRevision` to identify the assessed commissioning path.
- Specify Fabric assurance, scoped storage search, playback handoff and
  generation-safe management of exports and workload migration.
- Document the hybrid QUIC security profile and add a carrier-independent
  mapping bootstrap with framing and selection vectors.
- Tighten Device IR tagged shapes; producers must supply variant-specific
  fields and omit fields belonging to other variants.

Qualification covers schema and contract fixtures, examples, language tests
and generated bindings. Live carrier negotiation, host durability, storage
fencing and provider hardware are outside the qualification of this tag.
Language packages are versioned separately.

## 0.1.0-dev.10

- Establish the versioned reference index, shared graph and intent model, and
  draft infrastructure, routing, transport, network, lighting, hardware, and
  app authoring profiles. Map existing IR and wire boundaries without changing
  their encodings.
- Add a draft widget/app source schema, examples, and independent Python and
  TypeScript package checks. Representation assessments are synthetic; app
  installation, target renderers, and providers are not qualified by this release.
- Exercise deterministic lighting and routing decisions in Python and Node.
  Permission and aperture gates constrain choices independently of preferences.
- Include the existing upstream Device IR write-only SPI correction and
  descriptive firmware provenance work from `75659d3`.

This is an SDK reference prerelease. Existing registry status is preserved;
profile revisions and the new authoring schema remain draft. No new language
package version is published by this tag.
