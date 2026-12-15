# `spec/` — canonical Ozma interface contracts

Ozma's core is **[intent and attention](prose/core/reference.md#intent-and-attention)**:
what someone wants to happen, and what needs their attention along the way.

## Reference index

Use the SDK tag or commit to pin the whole reference. The revision column
identifies this draft profile's semantics within that snapshot; it is not a
wire version or an assertion of runtime support. The common model applies
when a profile invokes it. Implementations claim individual optional profiles,
not the entire catalog by default.

| Profile and revision | Dependencies and encoded boundary | Evidence in this snapshot |
|---|---|---|
| [Service dispatch, draft 1](prose/core/service-dispatch.md) | `org.ozma.service-dispatch/1` | Synthetic systemd socket activation and mesh-admitted GPU dispatch; systemd unit byte round trip; no live service-manager qualification |
| [Controller capabilities, draft 1 revision 6 (ABI 1.3)](prose/core/controller-capability.md) | `org.ozma.controller-capability/1`, `org.ozma.capability-wire/1`; service dispatch; signature sets and policy from `org.ozma.crypto-suite/1` and `org.ozma.crypto-policy/1` | [Manifest](../conformance/golden/controller-capability-v1.json) and [wire](../conformance/golden/capability-wire-v1.json) vectors with test-key signatures; no capability host or worker qualification |
| [Device management, draft 1](prose/core/device-management.md) | `org.ozma.device-management/1` | Intune intent parity mapping; synthetic targeting, approval and capture cases; no live tenant or enforcement qualification |
| [Software inventory, draft 1](prose/core/software-inventory.md) | `org.ozma.software-inventory/1` | Synthetic Steam, Store, dpkg and winget snapshot; byte round trip; no live source qualification |
| [Service catalog, draft 1](prose/core/service-catalog.md) | `org.ozma.service-catalog/1` | Synthetic store, thaw and GPU power-on planning cases; no store or power provider qualification |
| [Extended device characterization](prose/profiles/device-characterization.md) | `org.ozma.device-characterization/1` | Synthetic class, model and connector claims; native document round trip |
| [Terminal graph, draft 1](prose/profiles/terminal.md) | `org.ozma.terminal-graph/1` | Synthetic multi-presentation, style, resize and clipboard-routing cases; tmux, alacritty and ssh_config round trips; live tmux layout check; no runtime qualification |
| [Directory fidelity](prose/core/scoped-access.md#directory-fidelity-target-normative) | `org.ozma.directory-ir/1` | Offline Graph collection and AD LDIF reconstruction; synthetic hybrid scope only |
| [Vaults, draft 1](prose/core/vaults.md) | `org.ozma.vault-graph/1` | Synthetic custody, release-mode and lock cases; byte round trip; no provider qualification |
| [Scoped access, draft 1](prose/core/scoped-access.md) | `org.ozma.scoped-access/1` | Synthetic pinned-read and revocation cases; no live provider qualification |
| [Object storage and indexed search, draft 1](prose/profiles/object-storage.md) | Scoped references, provenance and disclosure apertures across storage views | [Snapshot/album negative-query fixture](../conformance/suites/core/test_storage_query.py); no live provider qualification |
| [Native service contracts and Contract IR](prose/core/service-contract.md) | `org.ozma.service-contract/1`, `org.ozma.contract-ir/1` | JSON reconstruction and synthetic cross-binding coverage outcomes; no general dialect equivalence claim |
| [Fulfillment declarations, draft 1](prose/core/fulfillment-declaration.md) | `org.ozma.fulfillment-declaration/1` | [SDK discovery vectors](../conformance/golden/fulfillment-discovery.json) and exact-match pilot bindings; no general composition or freshness qualification |
| [Intent planning services, draft 1](prose/core/intent-planning.md) | `org.ozma.planner-offer/1`; Core, service contracts, fulfillment declarations and Control | SDK discovery vectors; local planner substitution and invalid-proposal fixtures; no remote planner wire qualification |
| [Resource adoption](prose/profiles/resource-adoption.md) | `org.ozma.adoption-path/1`, `org.ozma.detection-profile/1` | TypeScript detection and planning, including [LIFX Matter and legacy AP paths](prose/profiles/lifx-onboarding.md); no hardware qualification |
| [Fabric fulfillment and assurance, draft 1](prose/core/fabric-assurance.md) | Core, Control, service contracts and transport graph; no new wire encoding | Architecture and ten acceptance criteria; composition proofs and performance qualification pending |
| [Reference core, draft 1](prose/core/reference.md) | No new wire encoding | [Core fixtures](../conformance/suites/core/README.md), exercised subsets only |
| [Control, draft 1](prose/core/control.md) and [security and data lifecycle](prose/core/security-and-data-lifecycle.md) | Graph authority, admission and enforcement evidence; no new wire encoding | Draft semantics |
| [Boot integrity and operating-mode evidence, draft 1](prose/profiles/boot-integrity.md) | Control and trust-provider evidence; `org.ozma.boot-integrity-claim/1`; no mandatory attestation format | [Envelope vectors](../conformance/golden/boot-integrity-claim-v1.json); no boot provider or platform qualification |
| [Attention, draft 1](prose/core/attention.md) | Core, Control and temporal intent; [generic `notify` effect](prose/core/attention.md#the-notify-graph-effect) for timers, alarms and other workflow occurrences | Synthetic offer and cue lifecycle; no delivery provider qualification |
| [Media continuity, draft 1](prose/profiles/media-continuity.md) | Core, temporal intent, attention and Control; no playlist or playout wire encoding | [Synthetic intent revision and handoff trace](../conformance/golden/intent-attention-evening.json); no live playout, receiver or catalogue qualification |
| [Temporal intent, draft 1](prose/core/temporal-intent.md) | Core lifecycle; no scheduler ABI | Draft semantics; no scheduling qualification |
| [Infrastructure self-description, draft 1](prose/profiles/infrastructure.md) | Core; composes with transport and network | Synthetic cutover case; no mesh or provider qualification |
| [Local lighting, draft 1](prose/profiles/local-lighting.md) | Core; synthetic provider interface | [Lighting vectors](../conformance/golden/core-lighting-draft.json), Python and Node consumers of one named policy |
| [Zigbee IR and provider plan, draft 1](prose/profiles/zigbee-ir.md) | Provider-neutral Zigbee state and migration contract; no runtime qualification | [Round-trip fixture](../conformance/roundtrip/fixtures/zigbee-ir.json); no provider adapter qualification |
| [Zigbee IR and provider plan, draft 1](prose/profiles/zigbee-ir.md) | Provider-neutral Zigbee state and migration contract; no runtime qualification | Plan only; provider profiles and round-trip evidence pending |
| [Home Assistant mesh coverage, draft 1](prose/profiles/home-assistant.md) | Core, infrastructure, Control, temporal intent and attention; no new wire encoding | Explicit coverage target; no full runtime qualification |
| [Incident response, draft 1](prose/profiles/incident-response.md) | Attention, temporal intent and Control | Draft semantics; parity target |
| [Communication, draft 1](prose/profiles/communication.md) | Core, attention, Control and transport | Draft semantics; no live bridge qualification |
| [Correlated host hardware, draft 1](prose/profiles/host-hardware.md) | Core; synthetic normalized reports | [Hardware vectors](../conformance/golden/host-hardware-draft.json), no provider qualification |
| [Signal routing, draft 1](prose/profiles/routing.md) | Core, transport graph; existing session protocol retains its own encoding | [Synthetic admission and ranking](../conformance/golden/signal-routing-draft.json); no portable media-router conformance claim |
| [Transport graph, draft 1](prose/profiles/transport-graph.md) | Core; carrier-independent mappings and optional [mapping bootstrap v1](prose/protocol/mapping-bootstrap-v1.md); existing wire contracts stay independent | Bootstrap byte vector and non-IP stream qualification scenario; no live provider or reducer qualification |
| [Network, draft 1](prose/profiles/network.md) | Core and transport graph; no provider wire changes | Synthetic cutover fixture; no live forwarding qualification |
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

This repository is the canonical source for its specification artifacts;
their status and applicability are independent. The AGPL runtime
([`ozmalabs/ozma`](https://github.com/ozmalabs/ozma)) consumes it through the
`sdk/` submodule and must not keep its own editable copy.

| Path | What it is | Consumed by |
|---|---|---|
| `proto/ozma/v1/*.proto` | Protobuf session protocol (`ozma.v1`, 14 files) | `ozma-protocol-proto` (Rust), `controller/proto_gen` (Python) |
| `proto/baseline.bin` | Last released `FileDescriptorSet` for `buf breaking` | runtime CI |
| `schemas/device/` | Device IR and partial-import JSON Schemas | `ozma-device-ir`, importers, controller |
| `prose/device-firmware-provenance.md` | Optional firmware methods, builds, security provenance, and version transitions in Device IR | device database, update planning |
| `schemas/device/firmware-manifest-v1.schema.json` | Target-bound Core + HAL + feature-module composition manifest | firmware builders and runtimes |
| `schemas/device/device-hal-request-v1.schema.json` | Typed, bounded request/result contract between firmware modules and target HALs | firmware runtimes and HALs |
| `schemas/display/` | Widget IR, physical scene, remote UI IR, display definition, application graph, font, source, report, vibe, asset pack | `ozma-display-ir`, renderer, controller |
| `prose/profiles/object-storage.md` | Objects, storage views, revisions, references, disclosure-scoped indexed search and native storage adapters | storage/index providers and SDK consumers |
| `registry.json` | Authoritative list of `org.ozma.*` schema ids with owner and status | drift CI, validators |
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
