# `spec/` — canonical Ozma interface contracts

Ozma's core is **[intent and attention](prose/core/reference.md#intent-and-attention)**:
what someone wants to happen, and what needs their attention along the way.

## Reference index

Choose an [SDK aperture](../docs/sdk-apertures.md) for orientation,
implementation, review or verification. Use the [SDK graph and structural invariants](../docs/sdk-graph.md)
to trace contract identities, dependencies, rationale and relevant checks.
The [maintenance DAG](../docs/sdk-graph-plan.md) tracks gaps in that coverage.

Use [well-formedness across profiles](prose/core/reference.md#well-formedness-across-profiles)
when deciding what a contract, implementation or test needs to preserve.
The [worked review](../docs/world-workspace-ge-review.md) includes both an
omitted distinction and an unnecessary invalidation in the same pilot.

[World Graph and interactive workspaces, draft 1](prose/profiles/world-graph.md)
joins scoped physical, logical and simulated subjects with terminal and spatial
views. Prose proposal; [pilot evidence and open gates](../docs/world-workspace-plan.md)
do not establish a new wire version or production twin support.

The [portable application delivery plan](../docs/portable-app-roadmap.md) tracks
manifest compatibility, shared provider tests and planned client tooling.

Use the SDK tag or commit to pin the whole reference. The revision column
identifies this draft profile's semantics within that snapshot; it is not a
wire version or an assertion of runtime support. The common model applies
when a profile invokes it. Implementations claim individual optional profiles,
not the entire catalog by default.

| Profile and revision | Dependencies and encoded boundary | Evidence in this snapshot |
|---|---|---|
| [OzmaDS, draft 1](prose/profiles/ozmads.md) | General data service proposal; OzmaFS remains the file view | [D0–D13 and extension gates](../docs/ozmads-roadmap.md); no generic provider qualification |
| [Service dispatch, draft 1](prose/core/service-dispatch.md) | `org.ozma.service-dispatch/1` | Synthetic systemd socket activation and mesh-admitted GPU dispatch; systemd unit byte round trip; no live service-manager qualification |
| [Host resource lease, draft 1](prose/core/resource-lease.md) | `org.ozma.resource-lease/1` | `docs/resource-lease-integration.md`; offline multi-resource admission, fencing and reclamation vectors; no live host enforcement qualification |

| [Controller capabilities, draft 1 revision 8 (ABI 1.5)](prose/core/controller-capability.md) | `org.ozma.controller-capability/1`, `org.ozma.capability-wire/1`; service dispatch; signature sets and policy from `org.ozma.crypto-suite/1` and `org.ozma.crypto-policy/1` | [Manifest](../conformance/golden/controller-capability-v1.json) and [wire](../conformance/golden/capability-wire-v1.json) vectors with test-key signatures; no capability host or worker qualification |
| [Device management, draft 1](prose/core/device-management.md) | `org.ozma.device-management/1` | Intune intent parity mapping; synthetic targeting, approval and capture cases; no live tenant or enforcement qualification |
| [Software inventory, draft 1](prose/core/software-inventory.md) | `org.ozma.software-inventory/1` | Synthetic Steam, Store, dpkg and winget snapshot; byte round trip; no live source qualification |
| [Service catalog, draft 1](prose/core/service-catalog.md) | `org.ozma.service-catalog/1` | Synthetic store, thaw and GPU power-on planning cases; no store or power provider qualification |
| [Extended device characterization](prose/profiles/device-characterization.md) | `org.ozma.device-characterization/1` | Synthetic class, model and connector claims; native document round trip |
| [Terminal graph, draft 1](prose/profiles/terminal.md) | `org.ozma.terminal-graph/1` | Synthetic multi-presentation, style, resize and clipboard-routing cases; tmux, alacritty and ssh_config round trips; live tmux layout check; no runtime qualification |
| [Directory fidelity](prose/core/scoped-access.md#directory-fidelity-target-normative) | `org.ozma.directory-ir/1` | Offline Graph collection and AD LDIF reconstruction; synthetic hybrid scope only |
| [Vaults, draft 1](prose/core/vaults.md) | `org.ozma.vault-graph/1` | Synthetic custody, release-mode and lock cases; byte round trip; no provider qualification |
| [Scoped access, draft 1](prose/core/scoped-access.md) | `org.ozma.scoped-access/1` | Synthetic pinned-read and revocation cases; no live provider qualification |
| [Object storage and indexed search, draft 1](prose/profiles/object-storage.md) | Scoped references, provenance and disclosure apertures across storage views | [Snapshot/album negative-query fixture](../conformance/suites/core/test_storage_query.py); no live provider qualification |
| [OzmaFS, draft 1](prose/profiles/ozmafs.md) | `org.ozma.storage-reference/1`; item, catalog, open and native Git graph service contracts | Contract validation and native Git graph vectors; no provider qualification |
| [Repository context, draft 1](prose/profiles/repository-context.md) | `repository-context/draft-1` native read-only `taskContext`; pinned loopback HTTPS/JSON v1 | SDK validator vectors and TLS integration with Ozagia; provider disclosure policy is unqualified |
| [Instruction map, draft](prose/core/instruction-map.md) | `ozagia.instruction_map.v0`; strict schema root and proposal `$defs` | [Vectors](../conformance/golden/instruction-map-draft.json) checked against Ozagia's validator, 6 gold briefs and 1,447 L2 compile targets; no dispatch qualification |
| [Graph-only inference, v1](../docs/graph-only-inference.md) | Transport-independent scoped graph request/result; v1 Ozagia wire identifiers preserved | Shared SDK conformance vectors; no live dispatch or workflow authority |
| [Storage IR, draft model](prose/profiles/storage-ir.md) | Provider-preserving infrastructure graph for storage topology, capabilities and evidence | Mapping and qualification plan; schema and adapters pending |
| [Storage graph, draft model](prose/profiles/storage-graph.md) | Shared data graph for filesystem, database, object and native graph projections | Provider capability and qualification plan; schema and adapters pending |
| [HTTP resources, draft model](prose/profiles/http-resources.md) | HTTP/S items, URL opens, variants, authorization, change coverage and search | Binding and qualification plan; provider pending |
| [Document IR, draft model](prose/profiles/document-ir.md) | Native document models, semantic projections, anchors and fidelity | Structured-text qualification plan; schema and codecs pending |
| [Media IR, draft model](prose/profiles/media-ir.md) | Native media, live captures, metadata, spatial/temporal anchors, previews and icons | Media binding qualification plan; schema and providers pending |
| [Native service contracts and Contract IR](prose/core/service-contract.md) | `org.ozma.service-contract/1`, `org.ozma.contract-ir/1` | JSON reconstruction and synthetic cross-binding coverage outcomes; no general dialect equivalence claim |

| [Fulfillment declarations, draft 1](prose/core/fulfillment-declaration.md) | `org.ozma.fulfillment-declaration/1` | [SDK discovery vectors](../conformance/golden/fulfillment-discovery.json) and exact-match pilot bindings; no general composition or freshness qualification |
| [Intent planning services, draft 1](prose/core/intent-planning.md) | `org.ozma.planner-offer/1`; Core, service contracts, fulfillment declarations and Control | SDK discovery vectors; local planner substitution and invalid-proposal fixtures; no remote planner wire qualification |
| [Resource adoption](prose/profiles/resource-adoption.md) | `org.ozma.adoption-path/1`, `org.ozma.detection-profile/1` | TypeScript detection and planning, including [LIFX Matter and legacy AP paths](prose/profiles/lifx-onboarding.md); no hardware qualification |
| [Fabric fulfillment and assurance, draft 1](prose/core/fabric-assurance.md) | Core, Control, service contracts and transport graph; no new wire encoding | Architecture and ten acceptance criteria; composition proofs and performance qualification pending |
| [Reference core, draft 1](prose/core/reference.md) | No new wire encoding | [Core fixtures](../conformance/suites/core/README.md), exercised subsets only |
| [C1 session plan, draft 1](prose/core/session-plan.md) | `org.ozma.session-plan/1`; existing experimental Setup JSON | Admission and effect vectors checked against the runtime C1 fixture and Python Setup producer |
| [Application, interaction and presentation hints](prose/profiles/application-interaction.md) | `org.ozma.application/1`, `org.ozma.interaction/1`, `org.ozma.presentation-hints/1` | Draft; [controller vectors](../conformance/golden/application-interaction.json), bidirectional adapter tests, no host qualification |
| [WebMCP](prose/profiles/webmcp.md) | Application and interaction draft 1, imperative projection | TypeScript tests and [optional Chromium probe](../conformance/webmcp_browser.py) |
| [Web service and Ozagia console](prose/profiles/web-service.md) | `org.ozma.web-service/1`, `ozagia-console/draft-1` | Same-origin JSON/SSE, Rust wire types, TypeScript client and [provider probe](../conformance/ozagia_console_provider.py) |
| [Live application identity, draft 1](prose/profiles/application-identity.md) | `org.ozma.application-identity/1`; companion to Application Graph v1 | Two-instance, rebind and legacy compatibility vectors checked against the controller projection |
| [Controller HTTP API v1, draft snapshot](openapi/README.md) | Generated OpenAPI 3.1 projection of reviewed public operations | Verified against the pinned controller export; no blanket compatibility claim for controller HTTP routes |
| [Control, draft 1](prose/core/control.md) and [security and data lifecycle](prose/core/security-and-data-lifecycle.md) | Graph authority, admission and enforcement evidence; no new wire encoding | [Synthetic decision and lifecycle vectors](../conformance/golden/control-draft.json); runtime enforcement pending |
| [Boot integrity and operating-mode evidence, draft 1](prose/profiles/boot-integrity.md) | Control and trust-provider evidence; `org.ozma.boot-integrity-claim/1`; no mandatory attestation format | [Envelope vectors](../conformance/golden/boot-integrity-claim-v1.json); no boot provider or platform qualification |
| [Attention, draft 1](prose/core/attention.md) | Core, Control and temporal intent | Draft semantics; no delivery provider qualification |
| [Media formats and transform capabilities, draft 1](prose/profiles/media-format.md) | `org.ozma.media-format/1`, `org.ozma.media-transform-capability/1`, `org.ozma.media-transform-plan/1` | [Track identity, HDR/Dolby Vision facts, unknown-track, color-conversion and transform-plan composition checks](../conformance/suites/media); schema and fact-semantics tests only; no provider qualification |
| [Temporal intent, draft 1](prose/core/temporal-intent.md) | Core lifecycle; no scheduler ABI | Draft semantics; no scheduling qualification |
| [Infrastructure self-description, draft 1](prose/profiles/infrastructure.md) | Core; composes with transport and network | Synthetic cutover case; no mesh or provider qualification |
| [Local lighting, draft 1](prose/profiles/local-lighting.md) | Core; synthetic provider interface | [Lighting vectors](../conformance/golden/core-lighting-draft.json), Python and Node consumers of one named policy |
| [MQTT lighting, draft 1](prose/profiles/mqtt-lighting.md) | [Scoped bidirectional mapping](contracts/mqtt-lighting-v1.schema.json) for one lighting power interface | [Synthetic vectors](../conformance/golden/mqtt-lighting-draft.json) and a Mosquitto MQTT 5 loopback transport check; runtime adapter pending |
| [Spatial presentation, draft 1](prose/profiles/spatial-presentation.md) | `org.ozma.spatial-presentation/1`; effect sampling from resolved world-frame placements | [Synthetic vectors](../conformance/golden/spatial-presentation-v1.json) and a runtime geometry witness; no physical calibration claim |
| [World view, draft 1](../docs/world-view-v1.md) | `org.ozma.world-view/1`; independently required camera and environment capabilities, no effects | Python and TypeScript semantic validators over shared vectors; no host consumer qualification |
| [Cooked view, draft 1](../docs/cooked-view-v1.md) | `org.ozma.cooked-view/1`; digest-bound flat geometry and perspective | Shared vectors and independent Python wireframe preview |
| [Authored world, draft 1](../docs/authored-world-v1.md) | `org.ozma.authored-world/1`; scoped placements, materials and scenes | Python and TypeScript validation with shared vectors; landmark IDs and scope require an approved audience |
| [Home Assistant mesh coverage, draft 1](prose/profiles/home-assistant.md) | [Scoped observation record](contracts/home-assistant-observation-draft-1.schema.json); Core, infrastructure and Control | [Synthetic observation vectors](../conformance/golden/home-assistant-observation-draft.json); full runtime coverage pending |
| [Incident response, draft 1](prose/profiles/incident-response.md) | Attention, temporal intent and Control | [Synthetic direct-owner replay](../conformance/golden/incident-direct-owner-draft.json); runtime durability and paging qualification pending |
| [Zigbee IR and provider plan, draft 1](prose/profiles/zigbee-ir.md) | Provider-neutral Zigbee state and migration contract; no runtime qualification | [Round-trip fixture](../conformance/roundtrip/fixtures/zigbee-ir.json); no provider adapter qualification |
| [Media continuity, draft 1](prose/profiles/media-continuity.md) | Core, temporal intent, attention and Control; no playlist or playout wire encoding | [Synthetic intent revision and handoff trace](../conformance/golden/intent-attention-evening.json); no live playout, receiver or catalogue qualification |
| [Communication, draft 1](prose/profiles/communication.md) | Core, attention, Control and transport | Draft semantics; no live bridge qualification |
| [Correlated host hardware, draft 1](prose/profiles/host-hardware.md) | Core; synthetic normalized reports | [Hardware vectors](../conformance/golden/host-hardware-draft.json), no provider qualification |
| [Signal routing, draft 1](prose/profiles/routing.md) | Core, transport graph; existing session protocol retains its own encoding | [Synthetic admission and ranking](../conformance/golden/signal-routing-draft.json); no portable media-router conformance claim |
| [BPF frame mapping, draft 1](prose/protocol/bpf-frame-mapping-v1.md) | `org.ozma.bpf-frame-mapping/1`; descriptor encoding, codec ABI v1, key schedule `01` | [Descriptor and key-schedule vectors](../conformance/suites/core/test_bpf_frame_mapping.py); no reference codec, carrier-octet vectors or host qualification |
| [Transport graph, draft 1](prose/profiles/transport-graph.md) | Core; carrier-independent mappings and optional [mapping bootstrap v1](prose/protocol/mapping-bootstrap-v1.md); existing wire contracts stay independent | [Offline bootstrap validator](../tools/mapping_bootstrap.py), negative framing and transcript vectors; no live provider or reducer qualification |
| [Network, draft 1](prose/profiles/network.md) | Core and transport graph; experimental [`org.ozma.network-flow-evidence/1`](prose/core/network-flow-evidence-draft.md); no provider wire changes | Synthetic cutover and Linux/RouterOS fixture inference; no live forwarding qualification |
| [App authoring, draft 1](prose/profiles/app-authoring.md) | Core, Widget IR, Application Graph; `org.ozma.authoring-package/1` | [Source vectors](../conformance/golden/authoring-package-draft.json) exercised by Python and TypeScript; scripted representation assessments; no runtime installation claim |
| [Portable app runtime, draft 1](prose/profiles/portable-app-runtime.md) | Core identity and Control/security lifecycle; `org.ozma.portable-app/1`; private settings are distinct from object storage | Envelope schema vectors; provider semantics and host qualification pending |
| [Crypto suite and policy, draft 1](prose/core/crypto-suite.md) | `org.ozma.crypto-suite/1`, `org.ozma.crypto-policy/1`; signing domains for component, update, portable-app, core-generation, trial-outcome and capability signatures | [KAT vectors](../conformance/golden/crypto-kat-v1.json) on two Rust backends; [policy vectors](../conformance/golden/crypto-policy-v1.json) in Python and Rust; no HSM, KMS or peer interoperability qualification |

Prose defines semantics; schemas, Protobuf and API descriptions define their
encoded boundaries. A contradiction blocks publication until reconciled.
Examples and runtime guides are informative. Exact example traces describe
their pinned policy, not universal behavior. Existing IDs and wire contracts
retain their status; see the [schema registry](registry.json).
See [existing IR boundaries](prose/ir-boundaries.md) for mappings between the
graph model and Device, HAL, Widget, Application Graph, and display encodings.

This repository is the canonical source for its authored specification
artifacts; their status and applicability are independent. The AGPL runtime
([`ozmalabs/ozma`](https://github.com/ozmalabs/ozma)) consumes them through the
`sdk/` submodule and must not keep its own editable copy. For a generated
snapshot, the SDK publishes the versioned client artifact and records the
source from which it can be reproduced.

| Path | What it is | Consumed by |
|---|---|---|
| `proto/ozma/v1/*.proto` | Protobuf session protocol (`ozma.v1`, 14 files) | `ozma-protocol-proto` (Rust), `controller/proto_gen` (Python) |
| `proto/baseline.bin` | Last released `FileDescriptorSet` for `buf breaking` | runtime CI |
| `openapi/controller-v1.json` | Reviewed controller HTTP operations projected from a pinned runtime export | Client generators |
| `schemas/device/` | Device IR and partial-import JSON Schemas | `ozma-device-ir`, importers, controller |
| `prose/device-firmware-provenance.md` | Optional firmware methods, builds, security provenance, and version transitions in Device IR | device database, update planning |
| `schemas/device/firmware-manifest-v1.schema.json` | Target-bound Core + HAL + feature-module composition manifest | firmware builders and runtimes |
| `schemas/device/device-hal-request-v1.schema.json` | Typed, bounded request/result contract between firmware modules and target HALs | firmware runtimes and HALs |
| `schemas/display/` | Widget IR, physical scene, remote UI IR, display definition, application graph, font, source, report, vibe, asset pack | `ozma-display-ir`, renderer, controller |
| `prose/profiles/object-storage.md` | Objects, storage views, revisions, references, disclosure-scoped indexed search and native storage adapters | storage/index providers and SDK consumers |
| `registry.json` | Authoritative list of schema identifiers and document aliases with owner and status | drift CI, validators |
| `prose/` | IR, display-platform and authoring specifications | humans |
| `prose/protocol/` | Wire protocol prose (HID, discovery, video, audio, OTA) | humans |
| `prose/transport.quic-turn.md` | QUIC/TURN candidate and relay transport specification | humans, implementers |
| `prose/device-firmware-core.md` | Device IR, target HAL, Core, feature-module composition and conformance contract | firmware runtimes, builders |
| `../conformance/golden/device-firmware-manifest-v1.json` | Initial shared Core/HAL/module acceptance vectors | firmware runtimes, builders |
| `../conformance/golden/device-hal-request-v1.json` | Device HAL v1 typed request/result acceptance vectors | firmware runtimes, target HALs |

## Offline identifier resolution

Use the registry and files from the same pinned SDK snapshot. Each
`schemas[].id` is a contract identifier. Its optional `document` is relative
to `spec/`; absence means a known marker without a packaged document. Each
`documents[].id` names the local file at `path` (including prose). Each
packaged JSON Schema's root `$id` names that same file; a registered schema
document without a nonempty root `$id` fails loading. Different identifiers
for one file are lookup aliases; they do not change the value accepted in a
payload's `schema` or `schema_id` field. For example, `org.ozma.widget-ir/1`
and `https://ozma.io/schemas/display/ir-v1.schema.json` resolve to one file.
Existing schema IDs retain their original namespaces and resolve offline.
The inference contracts' original Ozagia wire identifiers and legacy schema
URLs remain lookup aliases for the SDK's canonical schema files.
Some `$id` values are already contract IDs.

Match the entire identifier exactly. Do not rewrite domains or versions,
derive paths from URLs, or fetch missing documents. Multiple bindings for
one spelling must agree or loading fails. In Python, use
[`load_registry(spec)`](../tools/schema_registry.py): `index[identifier]`
returns a local `Path`, returns `None` for a known documentless marker, or
raises `KeyError` for an unknown identifier. This is whole-document lookup;
fragment evaluation is a separate JSON Schema operation.

## Rules

**Native-state fidelity applies across IRs.** For each supported native
profile, import followed by export to that same profile must recover the
declared state from serialized IR alone and preserve its native interpretation.
Declare the scope, dialect revision, equality rule and evidence. A byte-exact
profile must reproduce the bytes, including uninterpreted extensions. A
semantic profile must specify which source distinctions are immaterial; when
those distinctions matter to the source the weaker claim is insufficient.
Never silently omit an obligation: reject unsupported export without partial
output. Cross-system mappings are separate, optional and report their own
limitations. See the [shared round-trip suite](../conformance/roundtrip/README.md).

1. **Edit here, not in the runtime.** A change lands as a commit in this
   repository, a new tag, then a submodule bump in `ozma`.
2. **Proto:** package `ozma.v1`, proto3, `buf lint`/`buf format` clean.
   `buf breaking` runs against `proto/baseline.bin`; field numbers are reserved
   and never reused. Regenerate `baseline.bin` only for a deliberate release.
3. **Schemas:** each `org.ozma.<name>/N` id is registered in `registry.json`.
   `draft` ids may change; `stable` ids only gain optional fields; a breaking
   change is a new `/N`.
4. **Licence:** MIT. Files moved from the runtime were relicensed by the
   copyright holder; keep the SPDX header on source files.
5. **No runtime code.** Only contracts, schemas, prose and thin
   validators/codegen live here.

## Provenance

`proto/`, `schemas/` and the authoring prose were moved from `ozmalabs/ozma` at
runtime commit `a1291ff8f` (2026-12-02) and relicensed MIT by the copyright
holder. `prose/protocol/` came from the retired `ozmalabs/protocol` submodule.
See `../NOTICE`.
