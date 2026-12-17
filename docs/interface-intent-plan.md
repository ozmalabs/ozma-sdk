# Interface intent and translation delivery plan

2026-12-17 · Proposed extension to the [delivery DAG](sdk-delivery-dag.md).
[Draft specification](../spec/prose/profiles/interface-intent.md). All nodes
below are open. These are separate evidence gates, not changes to the original
28-node counts. Start with fixtures against pinned candidates; require actual
consumer evidence before marking an integration qualified.

## Shared pilot and oracle

Use two nodes both labelled Studio in different meshes. Initially A is active,
B is selectable. Select B, edit a draft, change layout and reorder rows. B stays
selected, A active, draft intact, zero effects. Disable B before confirmation:
refuse. Re-enable under a new revision: old confirmation fails. Confirm freshly
and activate once. Lose the reply, then reconcile from the owner: B becomes
active with exactly one effect. Remount with reused row IDs and revoke access:
old input fails, hidden values disappear. Repeat in both translation directions.

Record instance, scoped entity, generation, state before/after, normalized
interaction, rule outcomes, owner receipt and effect count for each step.
Compare authorized traces with the headless core, allowing presentation-only
differences. A refused unsupported step is a negative test, not parity.

## Work packages

| ID | Needs | Lead | Deliverable and exit check |
|---|---|---|---|
| I0 | A1 candidate | SDK | Pin application, identity, authoring, attention and translation examples. Map reused fields and gaps. Register draft companion, vocabulary, host snapshot and resolution evidence schemas with offline references. Validate positive pilot and duplicate, dangling, stale and unknown-rule negatives. |
| I1 | I0 | SDK | Contract IR codecs and independent reference checker. Round-trip both revision directions, preserve opaque fields, refuse downgrade that loses a guard. Exercise all/any, inactive and unknown conditions, alternatives and unassessed witnesses. |
| I2 | I1, R2 candidate | SDK + controller | Portable Rust resolver and verifier, native and WASM. Test zero-step reachability, split vs indivisible groups, single writer with mirrored views, continuous feedback, held input on remap and preference stability. Distinguish conflict, unknown and budget exhaustion. |
| T0 | I0 | SDK | Directional adapter matrix, capture/provenance and per-feature loss records. Pin static, reactive, terminal and visual inputs. Test static effect vs reactive read-only, stale review and inferred control refusal. |
| T1 | T0, I1 | SDK | Inert HTML form and Qt Designer `.ui` subsets. Round-trip unchanged bytes; edit labels, ranges and disabled state; independently parse both outputs. Preserve unknown extensions or refuse conflicts. Signal-only handlers stay unbound. |
| T2 | T0, I1 | Ozagia + SDK | Live Svelte/DOM bridge on a non-production console slice. Test snapshot/patch gaps, focus, property-only changes, duplicate events, reorder, reconnect, permission loss and exactly one owner effect. Compare source-driven and Ozma-driven transitions. |
| I3 | I2, A3 pilot | Controller | Same Rust core headless, native Widget IR, locally executing browser WASM, PTY and piped CLI. Run shared trace; change theme and topology during editing. Demonstrate local navigation offline and explicit refusal of unmet continuous feedback. |
| I4 | I2, A2 pilot | OzmaOS | Advertise topology, input, feedback, audience and mode changes. Disconnect a display during handoff; verify no dual writer, no stale activation and redaction. Record memory, latency and fallback on an 8 GB class host; identify simulations. |
| I5 | I2, media owner fixture | Media | Bind playback, decoder and audio destination by identity. Remove a turning encoder, change destination and withdraw a feedback channel. Verify confirmed state, cancelled deltas, no retargeting and partial availability. |
| T3 | T1, T2, I3 | SDK + consumer leads | Import → Ozma → different target and back, including a typed CLI source. Supply explicit test handlers for executable subsets. Compare edited outputs and traces; reject static-only live feedback, visual-only activation and source-dependent standalone claims. |
| T4 | T3, I4 | OzmaOS + platform owners | Qualify AT-SPI, UI Automation and macOS AX separately on native hosts. Verify exported accessibility semantics and live source actions, revocation and opaque regions. Keep untested platforms unassessed. |
| IQ | I3–I5, T3, Q1/Q2 readers | SDK + consumers | Publish candidate evidence locally by adapter, version, direction, host and mode. Independent reader checks binding witnesses and traces, including deliberately corrupted evidence. Require T4 separately for each native bridge claim. |

## Local SDK checkpoint — I2 native/WASM verifier

State remains `candidate` for SDK-local reference checks; this does not establish a controller consumer, renderer, host authority or qualified integration.

| Work | Revision and command | Result and limitation |
|---|---|---|
| I2 Rust verifier | SDK commit `cb0284e13da0b4a1dd0e882d230f33479fec58ed`; code `rust/ozma-interaction/src/interface_intent.rs`, tests `rust/ozma-interaction/tests/interface_intent.rs`; fixture `conformance/golden/interface-intent-i0.json`, SHA-256 `f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9e48749fa3`. `TMPDIR=/applications/data/projects/ozmadev/.sdk-delivery-build/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.sdk-delivery-build/target cargo test --locked --manifest-path rust/Cargo.toml -p ozma-interaction --test interface_intent` → 5 passed; same env `cargo check --locked --manifest-path rust/Cargo.toml -p ozma-interaction --target wasm32-unknown-unknown` → passed. | Bounded candidate verifier checks snapshot conditions, typed known-predicate witness arguments, mandatory fail-closed outcomes, group same-surface/writer-conflict evidence and generation freshness; conflict, unknown, budget exhaustion and stale binding are distinct. Not a candidate selector/optimizer, renderer evidence, production rule checker or consumer qualification. Preference stability, continuous feedback delivery, opaque contract downgrade, true mirror-vs-writer surface model and zero-step reachability solver remain unimplemented; I2 stays open. |
| T1 bounded source adapters | SDK commit `72e66c242ef8b8d794006978671a26cc2ac6b74d`; `tools/interface_translation.py`, `conformance/suites/core/test_interface_translation.py`; `python3 -m unittest conformance.suites.core.test_interface_translation -v` → 4 passed. | Inert subset: one labelled numeric HTML input and one buddy-linked Qt `QSpinBox`. Both return original bytes for unchanged export and re-parse edited label/range/disabled state with an independent stdlib parser. Active HTML script/event handler, Qt signal connection and unsafe numeric edit refuse. Not a general HTML/Qt parser, executable task binding, preserved lossless source edit for all opaque extensions, or framework consumer qualification. T1 remains open pending wider corpus and external consumer evidence. |

### Local SDK checkpoint — I0, I1 and T0

## Local SDK checkpoint — I0, I1 and T0

State remains `candidate` for local review only; these rows do not change the
original delivery-DAG node count or qualify any host/provider.

| Work | Revision and command | Result and limitation |
|---|---|---|
| I0 shared intent and trace | SDK commit `025969f299d83e4dd892fed785a282759ce569f6` on `review/contract-coherence`; fixture `conformance/golden/interface-intent-i0.json`, SHA-256 `f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9e48749fa3`; predicate vocabulary SHA-256 `6f2638483410e7d8f607eae7d85bb73ba061d8eabdf7cad1b845ae857f0638a8`. `python3 -m unittest conformance.suites.core.test_interface_intent_i0 -v`. | Draft companion, vocabulary, generation-bound host snapshot, resolution and directional translation-evidence schemas registered in `spec/registry.json`; fixture references application, identity, authoring, attention and existing source/report examples offline. Duplicate ID, dangling reference, stale generation, unknown predicate, revocation and exactly-one-effect/owner-reconciliation cases pass. Both directions are represented by the normalized trace; adapters are declared candidate inputs/losses, not independent translation runs. Result is schema/reference evidence only, not a renderer/provider qualification. |
| I1 reference semantics | `python3 -m unittest conformance.suites.core.test_interface_intent_i1 -v`. | Independent Python oracle exercises all/any precedence, unknown/unassessed witnesses, inactive vs unknown conditions, mandatory fail-closed, opaque field preservation, and refusal when downgrade removes a `must` guard. No production codec or cross-language reader yet. |
| T0 directional matrix | Included in I0 shared fixture, validated by `test_interface_intent_i0.py`. | Static HTML import/export, reactive DOM import/export, terminal import/export and visual snapshot import are recorded per mode and direction. Explicit losses separate `unsupported`, `unassessed` and `inapplicable`; none is marked admitted. This is a planning/evidence matrix, not source capture or adapter execution. |

Follow-up: one named consumer must add its independently captured source and
normalized expected/actual trace to the shared fixture before claiming parity.
Keep I3/I4/I5/T1–T4/IQ open until their named owner supplies required runtime or
consumer evidence. I2's Rust code is a candidate verifier, not a resolver,
production rule checker or consumer qualification. T1's bounded parser/editor
is candidate subset evidence, not general HTML/Qt interchange. Existing R1/R2,
G1/G2, Q1/Q2 and release approvals are unchanged.

## Execution and handoff

1. SDK starts I0 and the shared trace. Consumers can prepare captured fixtures
   and expected refusals in parallel. Keep framework dependencies optional and
   out of the portable core. Assign one owner per shared fixture.
2. After I0, run I1 and T0 in parallel. After I1, parallelize resolver, static
   import and live bridge work as their other prerequisites permit. Feed I3
   evidence into A3, T2 into A4 and browser-specific checks into A5. Existing
   A3/A4/A5 gates do not depend on IQ; avoid circular prerequisites.
3. Each lead records exact source and adapter revisions, command, environment,
   fixture digest, expected and actual traces, residuals and rollback path in
   its own ledger. Link evidence here before changing a node to candidate.
   Qualification needs independent review; human usability and accessibility
   trials remain distinct from machine trace checks.
4. Roll back by disabling the candidate adapter, retiring bindings and returning
   to the original authorized surface if still valid. Never replay actions or
   downgrade required semantics. Existing publication, main merge, tag and
   production pin approvals remain in force.
