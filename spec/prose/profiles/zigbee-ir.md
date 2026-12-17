# Zigbee IR and provider plan (draft 1)

## Purpose

Ozma must not require a particular Zigbee coordinator, manager, or application.
An installation may continue using Home Assistant ZHA unchanged, adopt Ozma's
native coordinator, or use another supported Zigbee system. The Zigbee IR is
the portable boundary for describing, capturing, validating, and transferring
Zigbee state between these providers. It does not make provider participation
mandatory.

The IR is a serialized contract, not the coordinator runtime. Runtime code,
provider adapters, and graph projection belong in consuming implementations.

## Fidelity invariant

For every implemented provider profile, capture followed by apply/export to
that same provider must preserve all state in that profile's declared scope,
including native interpretation. This must be achievable from the serialized
IR alone. A profile declares its provider and dialect revisions, capture
scope, equality rule, and conformance evidence. Preserve uninterpreted native
fields and opaque payloads; do not discard extensions merely because Ozma does
not understand them. If an obligation cannot be represented or safely applied,
reject the operation without partial output or mutation.

Cross-provider translation is a separate, optional operation. It maps
understood shared semantics and reports unsupported, lossy, or target-specific
state before applying changes. Never claim lossless cross-provider migration
unless demonstrated for the exact source/target profiles and hardware.

## Model boundaries

The IR should represent, where a provider exposes them:

- provider identity, implementation/dialect version, capture time, and opaque
  provider-native state;
- coordinator identity and capabilities, radio/backend identity, and network
  identity/configuration;
- security material and counters as sensitive values with explicit handling;
- devices, IEEE/network addresses, endpoints, descriptors, clusters,
  attributes, bindings, groups, scenes, and other provider-visible relations;
- provenance for raw facts, normalized interpretations, and graph mappings;
- completeness, unsupported-state, and validation reports.

Every capture declares whether secrets are present and whether any values are
redacted. A redacted capture cannot be represented as a complete migration
backup. The first runtime slice also exposes a dry-run compatibility report
shape; applying a report with unsupported state, required rejoin, or destructive
operations is blocked pending explicit review.
At runtime, redacted IR may be inspected but same-provider export and native
snapshot restore reject it. Key wrappers redact debug output only; they do not
encrypt serialized bytes. Callers must protect serialized IR using Ozma's
authorized encrypted storage path before persistence or transport.

Keep raw protocol facts distinct from normalized capabilities. Graph identity
and policy remain Ozma concerns, not a replacement for source-provider state.
Secrets must be explicitly marked and protected by the enclosing storage and
authorization mechanism; redacted exports are not migration backups.

## Ownership and safe transfer

A Zigbee network has one active authority for coordinator writes, joining,
security counters, and membership changes. Import/capture is non-owning.
Transfer requires explicit authorization, target compatibility validation,
and a cutover that prevents concurrent writers. Record ownership transitions
and verify the target by observing the resulting network. A successful restore
command alone is not proof of migration.

Zigbee radios may be attached locally or reachable through Ozma mesh USB/serial
facilities. The IR describes provider state, not the transport. Implementations
must validate timing, exclusivity, failure recovery, and backpressure for each
radio/transport combination; remote reachability alone does not qualify a
radio backend.

## Provider roadmap

Initial profiles:

1. **ZHA/zigpy** — capture/apply adapter and same-provider fidelity suite.
2. **Ozma native (Ziggurat-based)** — native coordinator/runtime adapter and
   same-provider fidelity suite. Ozma may fork and extend Ziggurat, keeping
   Zigbee protocol/radio execution separate from Ozma graph semantics.

Later candidates, subject to capability and fidelity assessment:

- Zigbee2MQTT / zigbee-herdsman;
- deCONZ, including ConBee/RaspBee;
- other zigpy radio/provider combinations (including EZSP, ZNP, and ZiGate);
- other coordinator systems identified by users and implementation review.

Provider profiles are independent and optional. Adding one must not change the
core IR or make other providers depend on it. Device-handler/converter data
may inform normalized mappings, subject to provenance and license review.

## Phased implementation and acceptance

1. **Contract and test vectors:** register the draft schema; define provider
   envelopes, opaque-state preservation, secret treatment, and round-trip
   equality. Reject malformed or incomplete required state.
2. **ZHA adapter:** a first bounded JSON export capture/reconstruction path is
   implemented in `ozma-zigbee`. This preserves the opaque export document
   and exercises serialized-IR-only round trips, but is not a live Home
   Assistant integration and does not yet establish full ZHA backup fidelity.
   Next inventory supported ZHA/zigpy backup formats, secrets and restore
   operations; qualify them before claiming provider fidelity.
3. **Ziggurat-based native adapter:** establish fork/upstream policy, radio
   abstraction and first supported hardware; form/restore a network and
   project joined devices into the Ozma graph. Validate exclusive ownership.
The runtime currently has only a version-scoped opaque snapshot boundary in
   `ozma-zigbee`; there is no Ziggurat dependency, coordinator, backup format,
   or radio support yet. Upstream currently provides a binary v2 control
   protocol over COBS/serial or WebSocket; its server delegates network-state
   persistence to the host client, and the README describes ZCL as outside the
   stack. Thus integration requires Ozma-owned durable state and an Ozma graph
   application layer, not just embedding the server. The upstream manifest
   declares Apache-2.0, but pin and re-audit a commit before forking or copying.
   Do not treat the snapshot boundary as a qualified restore.
   The runtime now contains a small WebSocket frame client pinned to upstream
   commit `b846c8e7092d3a545561f5bf79f7d50784f28cda`, plus tested header and
   COBS framing helpers. It is not yet an operational Ziggurat provider: it
   now decodes response headers/status and queues asynchronous event and
   notification frames while awaiting the matching request response. It still
   does not implement persistence/provisioning, run ZCL, or project graph
   resources, and has no live server/radio test.
   `ozma-zigbee` now has an initial typed durable-network-state model for
   network identity, security keys/counters, per-device link keys and children.
   It is an Ozma-owned candidate format, not yet proven equivalent to
   Ziggurat's full persistence contract; route/address caches and provider
   events still require explicit recovery semantics.
4. **Cross-provider migration:** add explicit compatibility analysis, dry-run,
   authorized cutover, rollback limits, and post-cutover verification. Report
   every unrepresentable field and device outcome.
5. **Additional providers:** implement each roadmap adapter against its own
   round-trip suite before enabling cross-provider translation.

No phase may claim runtime support from schema or synthetic-fixture coverage
alone. Hardware, provider versions, fidelity scope, and limitations must be
reported separately.
