# SDK building blocks and cross-profile qualification

2026-12-16 · engineering plan. Existing [profile contracts](../spec/README.md)
remain authoritative. The tests below are acceptance criteria for future
promotion unless linked to an executable fixture. No new runtime, sidecar,
query engine, event broker or wire protocol is required.

| Start with | Owns | Consumer check |
|---|---|---|
| [Control](../spec/prose/core/control.md) | Scoped subjects, delegation and effect admission | [Authority negatives](../conformance/suites/core/README.md) |
| [Service contracts](../spec/prose/core/service-contract.md) | Operation signatures, outcomes, effects and recovery | Resolve exact revision via [registry](../spec/registry.json); validate payloads offline |
| [Dispatch](../spec/prose/core/service-dispatch.md) | Provider templates, instances and resource leases | [Mesh and holder checks](../conformance/suites/core/test_service_dispatch.py) |
| [Applications](../spec/prose/profiles/application-interaction.md) | Tasks, state, local transitions and hints | [Storage join and interaction replay](../conformance/suites/core/test_application_interaction.py) |
| [Portable runtime](../spec/prose/profiles/portable-app-runtime.md) | Package, capabilities, settings and logs | [Host delivery](portable-app-roadmap.md) |
| [Data services](../spec/prose/profiles/ozmads.md) | Logical data, views, progress and evidence | [Q01–Q13](ozmads-roadmap.md#qualification-matrix) |
| [Device and presentation IRs](../spec/prose/ir-boundaries.md) | Definitions and projections | [Native recovery and refusal](../conformance/roundtrip/README.md) |
| [Transports](../spec/prose/profiles/transport-graph.md) | Negotiated representation and delivery | Compare identical operations over each advertised mapping |

## Compatibility and evidence

Apply Buf-style compatibility checks beyond Protobuf. For each advertised
profile publish owner, maturity, exact dependencies, supported operations,
equality rule, old/new reader fixtures and a deprecation window **before**
promoting it. A stable incompatible change needs a new major identifier and
a migration path. For drafts, record breaking deltas and keep pinned evidence
reproducible. A changed declaration must not silently retain the same immutable
service revision. Test both reader/writer directions; reject unknown required
semantics before effects. Check regenerated clients for drift in every language
that ships generated code.

Following Dapr's shared test approach, use one fixture corpus across independent
readers. A provider declaration should reference existing service, dispatch and
capability records, not a second manifest vocabulary. Record **per case** the
profile and operation, provider and environment, fixture and build digests,
command, observation time, expiry or invalidation condition, evidence location,
verdict and limitations. Keep schema, oracle, native, fault and independent
qualification distinct. A skipped mandatory case cannot qualify a profile.

## Application composition and rollout

1. Borrow WIT's import/export and ownership distinctions. Bind a task to a
   versioned operation, optional or required manifest import, package digest
   and instance. Distinguish an owned resource from a borrowed handle. A borrow
   cannot outlive its lender, invocation or grant. Only an explicit transfer
   changes ownership. Exercise a missing import, use after release and attempted
   delegation beyond scope. A widget, command name or model hint grants nothing.
2. Keep registry discovery, orchestrator selection and authorization independent
   as in Arrowhead. Compare desired deployment and observed generation, record
   drift, refuse stale writers, verify health and rehearse rollback. Test a
   crash after launch intent and before readiness. Host enforcement belongs to
   the provider, including device OTA and workload fencing.
3. Apply CloudEvents and OpenTelemetry conventions at the adapter boundary:
   map event source + ID, type, subject and occurrence time separately from
   trace/span, request, idempotency key and receipt. A trace ID is neither an
   identity nor a replay key. Declare attribute stability, redaction and loss
   rules. An SSE comment is not an event; missing progress is not proof of
   completion. Keep WebMCP, MCP and A2A revisions independent of task semantics.
4. Require explicit effect evidence when projecting safety hints. The shared
   [effect vectors](../conformance/golden/effect-classification.json) cover
   omitted, empty and nonempty effects. A historical HTTP mapping does not
   authorize a new mapping. Require reviewed effect-free evidence before adding
   new safe GETs. Do not fabricate purity for existing Ozagia operations.

## Data and device qualification

| Gate | Mechanism to exercise | Failure that must be visible |
|---|---|---|
| D1–D3, Q01–Q03 | Zenoh-style hierarchical selectors within an authority. Resolve to scoped IDs before filtering. Replay the same query over local, brokered and network bindings. Give constrained devices a named bounded profile declaring maximum request, reply, in-flight bytes and depth. | Identical path in another mesh, wildcard over hidden entries, or exceeded budget. Refuse without leaking counts. Neither Arrow nor linked data is mandatory. |
| D1–D3, D9, Q02/Q09 | Following DSP/EDC, distinguish agreement, transfer and execution. Link their revisions, actors, scopes, expiry and evidence; check policy at each step. | Expiry at the exact boundary, revocation after planning or after transfer, stale lease or cross-instance receipt. A valid agreement does not prove delivery or execution. |
| D1, Q02 | Map AAS/Ditto semantic identifiers and aliases to scoped asset, model, revision and physical incarnation. Keep EdgeX-like protocol normalization in adapters. | Replaced device with the same name, firmware revision mismatch, permission for one feature presented for a different feature. |
| D4–D6, Q04–Q06 | Local-first clients may queue provisional changes under an explicit offline grant. Preserve base revision, caller, operation, key and payload identity. Reauthorize on reconnect and inspect receipts before replay. | Same key with changed content conflicts. Missing history is uncertain. Never merge a strong-consistency operation with an implicit CRDT policy. |
| D7–D8, Q07–Q08 | Declare per-operation snapshot, change and consistency guarantees. Distinguish a partition frontier from event-time closure. Exercise late corrections, retractions, compaction and restart against full recomputation. | Retention loss or epoch change yields an explicit gap, then a new authorized snapshot or termination. An offset cannot certify complete event time. |
| D10, E2, Q10–Q11 | Describe each data model's execution boundary and allowed conversions (BigDAWG/Polypheny). Compare native execution with optional Substrait lowering and Arrow batches via ADBC or Flight SQL. Test nulls, ties, precision, units and time zones. | Unsupported pushdown never expands aggregate-only authority into raw-row transfer. Report conversion loss or reject; no general optimizer required. |

For all rows, add the example to the existing profile first. Create a new
encoding only when an independent consumer cannot express a required
distinction with the current records. This table alone closes no gate.
