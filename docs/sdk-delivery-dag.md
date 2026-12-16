# Ozma SDK reconciliation and delivery DAG

Plan `sdk-coherence-01` · 2026-12-16 · owner: SDK maintainers · status: candidate under review

**Goal:** ship a reviewed SDK revision that Ozma, OzmaOS and Ozagia can consume
from clean checkouts. Prove one application across native, browser, terminal
and CLI hosts, then qualify additional services and data profiles individually.

**Baseline:** `main` at `f0126b9` (dev.13 candidate); controller SDK gitlink
`549db9b`; review branch `review/contract-coherence` at `9c2e56c` including
`e4fc595`. Recheck these inputs at kickoff. [Qualification rules](contract-coherence.md),
[portable app roadmap](portable-app-roadmap.md), [OzmaDS roadmap](ozmads-roadmap.md)
and [governance](../GOVERNANCE.md) define the detailed obligations. IDs here
are SDK-local. External gates in acceptance criteria require evidence from the
named consumer; they are not completed by SDK tests.

## How to execute

- The tables are the authoritative graph. `Needs` lists **all** direct blockers
  by ID, comma-separated; `-` means none. Start a node only when every blocker
  is `done`. Independent ready nodes may proceed in parallel. Coordinate edits
  to the registry, shared fixtures and release files through one SDK maintainer.
- `candidate` means implemented and tested locally, pending review and acceptance.
  `open` includes partial work. `done` requires linked evidence for the exact
  revision. `blocked` requires a named dependency or missing external evidence.
  Record changes in the ledger below. Never promote a skip to a pass.
- **First wave:** review C1–C3, start C0, Q1 and D0.1. Once C0 is accepted,
  start C4, C5 and R1. Use candidate commits for integration; no consumer needs
  a published release to run qualification. Only P3 advances production pins.
- Deliver small reviewed changes. SDK owns declarations, thin bindings and
  shared tests. Consumers own UI, execution, authorization, persistence and
  hardware enforcement. Do not add a new IR when an existing record can express
  the obligation. Do not require a sidecar, particular engine or bulk codec.

## Milestone 1 — reconcile contracts and histories

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| C0 | open | - | SDK + controller | Freeze both histories and consumer pins. Record the 4/82 divergence at baseline, registry/schema/proto and generated deltas, affected consumers, and old-reader fixtures including OzmaOS `86be6a6` and `5a99252`. Account for merge resolution `549db9b`. |
| C1 | candidate | - | SDK dispatch | Review `e4fc595`: full mesh/session and mesh/principal equality including warm leases; reject bare IDs without evidence. Retain `hostMesh` checks for host-native sharing. Verify same-ID/different-mesh and duplicate claims. |
| C2 | candidate | - | SDK applications | Review `9c2e56c`: all seven native service revisions resolve offline, storage-open works, scalar-only bindings fail early, outstanding updates to one slot serialize. Test missing references and stale replies. |
| C3 | candidate | - | SDK bindings | Review `9c2e56c`: omitted effects remain unknown for WebMCP and lost HTTP replies. Compare explicit empty, omitted, metered and write vectors. Review shared authority-denial fixture results in Python and Node. |
| C4 | open | C0 | SDK + controller + devices | Reconcile intent/attention, fulfillment declaration, planner offer, Zigbee IR and detection profiles from `d2b1773` and `67a026f`. Retain, version with migration, or explicitly retire each. Verify registry, examples, old/new consumers and no dropped obligations. |
| C5 | open | C0 | SDK + Ozagia | Audit all GET/POST effect claims, including 12 unspecified operations. Require explicit safe GET evidence for new bindings. Test duplicate JSON members, 503 provider codes, 429 retry metadata, wrong session/project, generic SSE subject matching and a second non-Ozagia service. Preserve unknown write outcomes. |
| C6 | open | C2 | SDK bindings | Define reversible argument projection or explicit unsupported results for seven scalar Git/item/storage operations. Test OpenRPC subset both ways and preserve policy outside lossy projections. Never guess an argument name. |
| G1 | open | C1,C3,C4,C5,C6,Q1 | SDK release lead | Accept one integrated baseline. Run old reader/new writer and reverse, including dispatch migrations and effect policy. Publish exact candidate SHA, changed contracts and residuals. No unaccounted consumer losses. |

## Milestone 2 — shared Rust and application delivery

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| R1 | open | C0 | SDK + OzmaOS + controller | Inventory `sdk-a5` broker, peer, crypto, signing and capability candidates. Record source, license, upstream owner, public ABI, dependencies and two consumers. Keep privileged launch and enforcement runtime-side. |
| R2 | open | R1,C1,C2 | SDK Rust | Create a buildable Rust workspace for reviewed portable crates, preserving `ozma-interaction` consumers. Pin versions and codegen. Test clean native and supported WASM builds and minimal features. Exclude host-only APIs from WASM. |
| R3 | open | R2,G1 | Controller + OzmaOS | Replace sibling worktree dependencies in isolated candidates. Demonstrate broker handshake, scoped multi-resource leases, revocation, renewal, release and issuer/domain separation in both consumers. Record controller A4/A6 and OS O1/P2 gaps; no duplicate owner after restart. |
| A1 | open | C2 | SDK application authors | Define one composition fixture joining task, service, hint, widget, authoring package, portable manifest, digest and live instance. Resolve optional vs required imports, owned vs borrowed handles and explicit transfer. Reject expired borrows, wrong instance, unresolved widgets and grant widening. |
| A2 | open | A1,C3 | SDK + OzmaOS | Crosswalk settings/logs, `org.ozma.fs.read`, storage and service grants. Verify package hash inputs, target substitution, denied activation, crash/reopen, cross-instance receipt denial and retention loss. Compare desired/observed generations and rehearse rollback. |
| A3 | open | A1,R2 | Controller UI | Run the web-client W0–W2 trace without a renderer, then through native widgets, local WASM, PTY and piped CLI. Preserve selection and drafts on layout changes, no dispatch during offline navigation, one authorized activation. Account for focus outside the current 14-path OpenAPI snapshot. |
| A4 | open | C5,A1,R2 | Ozagia | Execute O1–O3 per slice: compare Python and Axum on 16 bound method/path pairs. Disposition all 53 residual pairs as bound, private or deferred. Check SSE revocation, preview, idempotency, confirmation and lost replies. Preserve pinned repository-context and inference boundaries. |
| A5 | open | A3,A4,C3 | Web client + SDK | Exercise W3–W4 against integrated providers. Compare stock browser without tools and supported WebMCP variants; test wrong origin, revoked handle, no ambient disclosure, disabled tools and one effect. Keep browser, MCP and agent versions independent. |
| G2 | open | A2,A5,R3,Q2 | Consumer leads | Reproduce clean builds and joined traces for all three repositories at the G1 revision or a requalified successor. Require controller G-core for live authority, OS lifecycle evidence for hosted claims, and Ozagia O4 for hosted cutover. Keep unrelated optional targets explicitly unqualified. |

## Milestone 3 — data and provider qualification

This track runs alongside applications. `D0.1` etc. group existing OzmaDS work,
not new versions. The [D0–D13 / Q01–Q13 matrix](ozmads-roadmap.md#qualification-matrix)
controls data promotion. No data milestone is implicit in a base SDK release.

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| D0.1 | open | - | SDK data + OzmaOS | OzmaDS D0–D1: freeze FS0 `292e4c2` and current mappings; define scoped selectors, semantic asset aliases, units, precision, application/data references and explicit agreement → transfer → execution evidence. Keep physical identity distinct from labels and protocol adapters. |
| D2.3 | open | D0.1,C1,C3,Q1 | SDK data + devices | D2–D3: independent readers, bounded constrained-device budgets, scoped discovery and query equivalence across local/brokered/network paths. Exercise Q01–Q03 and Q09 including actual lease expiry, revoked delegation and hidden counts. |
| D4.6 | open | D2.3,C6 | Storage providers | D4–D6: item CAS, pagination, SQL/KV and offline reconciliation. Test exact retry, altered content, cursor scope, quota, commit interruption and stale base. Never implicitly merge strong-consistency changes. |
| D7.9 | open | D4.6 | Data + transport | D7–D9: snapshot/change boundaries, units, watermarks, retractions, compaction, gap/resnapshot and remote negotiation. Compare incremental output with recomputation at each certified frontier. |
| D10.13 | open | D7.9,Q2 | SDK data + independent provider | D10–D13: demonstrate two-source execution boundaries, refuse raw fallback under aggregate-only grants, prove coverage and restore/downgrade with independent clients. Publish supported tuples and limitations. |
| E1.8 | open | D10.13 | Extension owners | Track extension releases independently. For E2 compare optional Arrow/ADBC/Flight SQL and Substrait mappings with native nulls, ties and precision. For E3 require document/media identity and revision oracles. Mark each extension separately; never infer whole-family support. |

## Milestone 4 — evidence, release and adoption

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| Q1 | open | - | SDK conformance | Publish machine-readable profile matrix with version, owner, maturity, dependencies, supported operations, equality, language, provider, digest, environment, evidence expiry and skip reason. Separate schema, fixture, native and fault verdicts. Keep correlation, trace, receipt and replay IDs distinct. |
| Q2 | open | Q1,C3,R2 | SDK CI | Run the same vectors in Rust and independent readers. Add separate pinned provider/browser jobs, clean package-install examples and compatibility drift checks. A missing mandatory test fails promotion. Preserve self-reported vs independently witnessed interpretation. |
| P1 | open | G1 | SDK docs + release | Publish current quickstarts for task authoring, services, devices and providers; include registry aliases, package links, ownership, migration notes, deprecation windows and test-only import/license policy. Verify clean installations and historical pins. |
| P2 | open | P1,G2 | SDK release lead | Review changelog and signed evidence per supported profile, run six existing workflows plus Q2, tag an immutable SDK revision and verify published artifacts. Distinguish a development release from any stable-profile promotion. |
| P3 | open | P2 | Each consumer | Separate reviewed pin changes for Ozma, OzmaOS and Ozagia. Verify paired UI/service versions, restart, downgrade and one writer. Roll back the affected consumer on mismatch. Never rewrite earlier evidence or automatically replay mutations. |

## Evidence ledger

| Nodes | Revision and evidence | Remaining decision |
|---|---|---|
| C0 baseline | `f0126b9`: six upstream workflows passed. Local review found history divergence and 15 self-reported round trips. | Freeze consumer revisions and deltas. |
| C1 | `e4fc595`: 11 dispatch tests including cross-mesh and host-mesh cases. | Review draft migration and consumer evidence. |
| C2, C3 | `9c2e56c`: 237 Python core cases (232 passed, five optional skips), 28 TypeScript tests, two Node authority checks and 15 self-reported round trips. | Integrated candidate review; not independent runtime qualification. |

For each subsequent result append the source and consumer SHAs, command,
fixture digest, host, verdict, limitations and evidence path. Reopen affected
nodes on semantic drift. On a failed integration gate retain the last proven
tuple and independently rerun its failing consumer before promoting a successor.
