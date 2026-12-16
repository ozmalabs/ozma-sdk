# Ozma SDK reconciliation and delivery DAG

Plan `sdk-coherence-01` · 2026-12-16 · owner: SDK maintainers · status: candidate under review

**Goal:** ship a reviewed SDK revision that Ozma, OzmaOS and Ozagia can consume
from clean checkouts. Prove one application across native, browser, terminal
and CLI hosts, then qualify additional services and data profiles individually.

**Baseline:** `main` at `f0126b9469547e53af94a0a4a62b209da45ff3f0`
(`f0126b9`, dev.13); controller Ozma gitlink `549db9beb5949d2d99e502ddca838de88d7c43fd`
(`549db9b`); review branch at kickoff `c2a30fe13dab7721f0ae5307ba1b4d68595d70e8`
(`c2a30fe`) including `e4fc595` and `9c2e56c`. `git rev-list --left-right --count
f0126b9469547e53af94a0a4a62b209da45ff3f0...549db9beb5949d2d99e502ddca838de88d7c43fd`
returned `82 4` (main-only / pin-only commits). Pin-only `8e23f55` is the
qualified-dispatch fix, resolved by pin merge `549db9b`; `67a026f` adds
`zigbee-ir` and `detection-profile`; `d2b1773` adds intent/attention lifecycle
contracts and vectors. `main` lacks the four schema families referenced by
Ozma's `ozma-zigbee/src/lib.rs` and related SDK package paths. The downstream
OzmaOS FS0 reference is `292e4c2444b82a587f2f0cb416bc2bb9988aa83b`;
`86be6a6230b714756cad06b2cd337ea3f339c535` and
`5a99252da31e8d0be9aaa2a19b164635be9a4349` remain explicit old-reader/portable
manifest history evidence, not equivalent to the runtime pin. See the [C0/D0.1
baseline record](fs0-data-compatibility.md) for immutable paths, contracts,
fixture and protobuf/generated-binding deltas. Recheck these inputs at kickoff.
[Qualification rules](contract-coherence.md),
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
| C0 | candidate | - | SDK + controller | Frozen SHA/pin/FS0 inputs, exact 82/4 history count, pin-only commits, merge resolution, paths and schema/proto/generated deltas recorded above and in [baseline](fs0-data-compatibility.md). Runtime consumers unchanged. Old/new reader runs at `86be6a6`/`5a99252` and four-schema migration still required. |
| C1 | candidate | - | SDK dispatch | `e4fc595` review: compares full qualified identities, rejects bare session/principal IDs, retains `hostMesh`. Added same-local-ID/different-mesh and warm duplicate full-scope claim regressions; reviewed Python reference. Live lease renewal/release/expiry evidence remains external. |
| C2 | candidate | - | SDK applications | `9c2e56c` review: seven registered service revisions resolve offline; scalar inputs are refused at binding; slot updates serialize; stale replies reject. Focused offline reader tests pass. Native application-host parity remains open. |
| C3 | candidate | - | SDK bindings | Explicit empty/omitted/metered/write effects remain distinct; omitted is unknown for WebMCP and lost HTTP replies. Shared authority denial results verified in Python and Node fixture readers. Independent runtime authority is not established. |
| C4 | candidate | C0 | SDK + controller + devices | `docs/contract-coherence.md` maps pin-only `d2b1773` intent/attention and `67a026f` Zigbee IR/detection obligations, retaining exact immutable pin evidence and refusing semantic aliasing. Four schemas absent from main are accounted for. Consumer migration and provider/hardware evidence remain open. |
| C5 | candidate | C0 | SDK + Ozagia | Candidate TypeScript binding requires `safeGet`, parses JSON with duplicate-member rejection, preserves code/retry metadata and supports per-binding subject mapping; test includes second project SSE binding. Does not rewrite existing effect declarations. Test results and provider limits in ledger. |
| C6 | candidate | C2 | SDK bindings | `conformance/suites/core/test_scalar_projection_acceptance.py` explicitly refuses all seven scalar Git/item/storage operations; OpenRPC import requires a trusted policy mapping and lossy projection is rejected. No argument names guessed. |
| G1 | open | C1,C3,C4,C5,C6,Q1 | SDK release lead | Still requires exact integrated review SHA, migration runs in both reader directions against both fixture histories, signed/reviewed consumer residual disposition, and complete old/new consumer evidence. |

## Milestone 2 — shared Rust and application delivery

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| R1 | blocked | C0 | SDK + OzmaOS + controller | `../ozma/docs/controller-capability-migration-plan.md` records `a5-shared-crates` candidate SHAs (`e66a1c3`, A6 through `92d81b1`), but candidate source is not in the checked-out SDK and its policy says no consumers until provenance/two-consumer review. Ozma `ozma-crypto` is AGPL-3.0-only; OzmaOS broker/peer creds are runtime-owned. Need immutable crate sources, license/owner/ABI/dependency audit and real two-consumer integration. |
| R2 | blocked | R1,C1,C2 | SDK Rust | `rust/ozma-interaction` native tests and WASM compile pass locally, but this does not supply reviewed A5 portable crates. R1 evidence gates workspace promotion. Preserve existing crate consumers; no standalone workspace scaffold. |
| R3 | open | R2,G1 | Controller + OzmaOS | Replace sibling worktree dependencies in isolated candidates. Demonstrate broker handshake, scoped multi-resource leases, revocation, renewal, release and issuer/domain separation in both consumers. Record controller A4/A6 and OS O1/P2 gaps; no duplicate owner after restart. |
| A1 | candidate | C2 | SDK application authors | `conformance/golden/application-composition-join.json` and `test_application_composition_join.py` make the current unrelated records refuse full composition and exercise exact service/task and widget joins, required/optional imports, grant widening, wrong instance, borrow expiry and transfer boundaries. Refusal fixture is not a successfully joined deployable app; resolve mismatched app/package/digest records before acceptance. |
| A2 | candidate | A1,C3 | SDK + OzmaOS | `conformance/golden/portable-app-crosswalk-a2.json` and `test_portable_app_crosswalk_a2.py` pin OzmaOS `apps/core-dashboard-cli/app-manifest.json` to OS commit/blob/hash and SDK pin `86be6a6`; compare its distinct app identity, digest, settings namespace and required `org.ozma.fs.read` to the SDK example. SDK schema alone does not define deployment grants or package identity. At exact pin `86be6a6`, OS consumer test `scripts.test_dashboard_portable_manifest` (14 tests) passes; its CLI fixture with fake broker passes. Old validators at `86be6a6` and `5a99252` each accept their own example, current SDK example and OS manifest (three docs-only checks per revision); current validator accepts both historical example manifests. This proves manifest-shape compatibility only. Crash/reopen, cross-instance receipt denial, retention loss, desired/observed generations and rollback remain unqualified. | Integrated upgrade path and real host lifecycle/native qualification remain open. |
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
| D0.1 | candidate | - | SDK data + OzmaOS | `docs/fs0-data-compatibility.md` records immutable FS0/current text and schema/test digests, OzmaFS/graph/storage/Fabric crosswalk, semantic deltas, and open selector/asset alias/units-precision/application-data/agreement-transfer-execution decisions without a new IR. Focused OzmaFS/storage tests pass with CI dependencies. These records do not complete normative D1 contracts or host/provider evidence. |
| D2.3 | open | D0.1,C1,C3,Q1 | SDK data + devices | D2–D3: independent readers, bounded constrained-device budgets, scoped discovery and query equivalence across local/brokered/network paths. Exercise Q01–Q03 and Q09 including actual lease expiry, revoked delegation and hidden counts. |
| D4.6 | open | D2.3,C6 | Storage providers | D4–D6: item CAS, pagination, SQL/KV and offline reconciliation. Test exact retry, altered content, cursor scope, quota, commit interruption and stale base. Never implicitly merge strong-consistency changes. |
| D7.9 | open | D4.6 | Data + transport | D7–D9: snapshot/change boundaries, units, watermarks, retractions, compaction, gap/resnapshot and remote negotiation. Compare incremental output with recomputation at each certified frontier. |
| D10.13 | open | D7.9,Q2 | SDK data + independent provider | D10–D13: demonstrate two-source execution boundaries, refuse raw fallback under aggregate-only grants, prove coverage and restore/downgrade with independent clients. Publish supported tuples and limitations. |
| E1.8 | open | D10.13 | Extension owners | Track extension releases independently. For E2 compare optional Arrow/ADBC/Flight SQL and Substrait mappings with native nulls, ties and precision. For E3 require document/media identity and revision oracles. Mark each extension separately; never infer whole-family support. |

## Milestone 4 — evidence, release and adoption

| ID | State | Needs | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| Q1 | candidate | - | SDK conformance | `conformance/golden/profile-qualification-matrix-q1.json` has an executable validator and separate schema/fixture/native/fault verdicts, profile metadata, exact hashes/source/environment, command/result/evidence scope/expiry/skip data, provider status and non-interchangeable correlation/trace/receipt/replay identifiers. Native/fault/provider qualification remains unknown unless independently evidenced. |
| Q2 | open | Q1,C3,R2 | SDK CI | Run the same vectors in Rust and independent readers. Add separate pinned provider/browser jobs, clean package-install examples and compatibility drift checks. A missing mandatory test fails promotion. Preserve self-reported vs independently witnessed interpretation. |
| P1 | open | G1 | SDK docs + release | Publish current quickstarts for task authoring, services, devices and providers; include registry aliases, package links, ownership, migration notes, deprecation windows and test-only import/license policy. Verify clean installations and historical pins. |
| P2 | open | P1,G2 | SDK release lead | Review changelog and signed evidence per supported profile, run six existing workflows plus Q2, tag an immutable SDK revision and verify published artifacts. Distinguish a development release from any stable-profile promotion. |
| P3 | open | P2 | Each consumer | Separate reviewed pin changes for Ozma, OzmaOS and Ozagia. Verify paired UI/service versions, restart, downgrade and one writer. Roll back the affected consumer on mismatch. Never rewrite earlier evidence or automatically replay mutations. |

## Evidence ledger

| Nodes | Revision and evidence | Remaining decision |
|---|---|---|
| C0 | Source `f0126b9469547e53af94a0a4a62b209da45ff3f0`, pin `549db9beb5949d2d99e502ddca838de88d7c43fd`; `git rev-list --left-right --count f0126b9...549db9b` → `82 4`; pin-only commits `8e23f55`, `67a026f`, `d2b1773`, merge `549db9b`. Paths/digests and proto/generated TypeScript deltas recorded in `docs/fs0-data-compatibility.md`; schema migration list includes four schema paths referenced by downstream (directory IR, Zigbee IR, detection profile, interaction draft). For portable-app manifest only: current validator accepts both historical manifests and old validators at `86be6a6`/`5a99252` accept current example plus actual OS manifest (exact commands and counts under A2). | Full old/new migration remains open for non-portable schemas, generated bindings, dispatch lease identity and consumer wire behavior; pin-only history cannot be equated with shape validation. |
| C1 | Review candidate `e4fc5953985eb53603a4207b83b604ecc2a31a08` plus test additions after `c2a30fe`. `python3 -m unittest discover -s conformance/suites/core -p 'test_service_dispatch.py' -v` → 11 passed; covers same local ID/different mesh, unqualified scope, duplicate full-scope warm lease, hostMesh. `git show 549db9b:conformance/roundtrip/fixtures/service-dispatch.json` passed as historical data extraction but candidate `verify()` rejected the unqualified host-native lease because the pin lacks `hostMesh`; this is an explicit migration incompatibility, not an accepted old-reader/new-writer pass. | Pin migration for host-native mesh needs authoritative `hostMesh`; run consumer/provider renewal, release and expiry. |
| C2 | Candidate `9c2e56c` plus current regression tests: `python3 -m unittest discover -s conformance/suites/core -p 'test_application_interaction.py' -v` → 11 passed. Seven native service revisions resolve offline; scalar signatures fail early; outstanding per-slot updates serialize and stale replies reject. `python3 -m unittest discover -s conformance/suites/core -p 'test_scalar_projection_acceptance.py' -v` → 2 passed (seven scalar operations refused; OpenRPC policy remains trusted). | Native host parity, missing imports/stale consumer reply integration remain open. |
| C3 | `python3 -m unittest discover -s conformance/suites/core -p 'test_authority_boundaries.py' -v` → 2 passed; `node --test conformance/suites/core/authority-consumer.mjs conformance/suites/core/application-consumer.mjs` → 3 passed; TypeScript suite current result is 31 passed under C5. Fixture readers only; no independent host authority enforcement. | External authority-denial integration and provider runtime confirmation. |
| C4 | `docs/contract-coherence.md` reconciliation table references exact pin-only obligations and files for `d2b1773` intent/attention and `67a026f` Zigbee/detection. | Consumer migration/old-reader evidence and live scheduler, observer, provider/hardware fidelity. |
| C5 | Candidate TypeScript binding requires `safeGet`, parses JSON with duplicate-member rejection, preserves code/retry metadata and supports per-binding subject mapping; test includes second project SSE binding. `cd typescript && npm --cache ../.npm-cache test` → build + 31 passed, including JSON subject mismatch refusal for project and session, duplicate-member rejection, 503 code/uncertainty, 429 metadata and GET safety. Existing effect declarations unchanged. | Full Ozagia Axum comparison, 53 residual pairs, 16 real provider pairs and SSE lifecycle/fault qualification. |
| C6 | `python3 -m unittest discover -s conformance/suites/core -p 'test_scalar_projection_acceptance.py' -v` → 2 passed; all seven scalar operations refuse; no guessed input field. | Reversible projection or maintained unsupported status; external consumer compatibility. |
| A1 | `python3 -m unittest discover -s conformance/suites/core -p 'test_application_composition_join.py' -v` → 3 passed. Current application/package/manifest records intentionally refuse a complete join; transfer/borrow/grant negative vectors are reference-level only. | Create one accepted end-to-end composition on common app identity/package/digest and run in real host/renderer. |
| D0.1 | `docs/fs0-data-compatibility.md`; isolated CI-vendored environment: `python -m unittest discover -s conformance/suites/core -p 'test_ozmafs.py' -v` → 10 passed; `test_storage_query.py` → 3 passed. SDK and OzmaOS dashboard manifest validators → valid. | Selector, asset/physical identity, units/precision/time, app-data reference and agreement→transfer→execution decisions remain intentionally unresolved. No native data provider evidence. |
| Q1 | `python3 -m unittest conformance.test_profile_qualification_matrix -v` → 4 passed. Matrix paths/digests validated, exact scope and evidence fields present; native/fault provider statuses remain unknown. | Recompute source revision, artifact digests, environment and evidence timestamps after integrated commit; extend coverage to every advertised profile/tuple. |
| OzmaOS Core Dashboard | Current OS `5f7a9510ee1174eb24115a8eea1e5510b7d6f739`; manifest blob `cb76a1f72e46b0621b4ad7b5172fc58f4a8d450e`, SHA-256 `b2a0b78aed72ac414951a2399e7f156a97ce2fdea19a54ed1028b15d1aee22f6`; declared SDK pin `86be6a6230b714756cad06b2cd337ea3f339c535`; consumer helper/test blobs in A2 fixture. With detached SDK pin: `(cd ../ozmaos && OZMA_SDK_ROOT=<detached-86be6a6> python3 -m unittest scripts.test_dashboard_portable_manifest -v)` → 14 passed, no skips. Current candidate: `python3 tools/validate-portable-app.py ../ozmaos/apps/core-dashboard-cli/app-manifest.json` → valid; OS test helper rejects candidate SHA as unapproved (observed when mistakenly run against candidate), so no candidate upgrade claim. `(cd ../ozmaos && apps/core-dashboard-cli/test.sh)` → fixture output passed with fake broker. | SDK-pinned validator/translation and CLI fake-broker smoke only; no live host enforcement, lifecycle, crash/reopen, cross-instance, lease or rollback evidence. |
| Ozagia provider consumer | Ozagia `aed099407b9ae806f6c8a09e3cc22c037712849b`; `PYTHONPATH="../ozagia/src:../ozagia/tests" ../ozagia/.venv/bin/python -m pytest -q conformance/ozagia_console_provider.py` → 3 passed, 2 unregistered `runs_default` marker warnings. This separate interpreter has real Ozagia dependencies; direct SDK source is exposed via PYTHONPATH. | Repository-context only; no O1–O3 console method/path, 53 residual pairs or hosted O4 evidence. |
| Rust | `74819644e0ebe571937f43c9e369717e451061d2` adds `safeGet` and optional `subject` route fields with camelCase Serde mapping plus round-trip assertions in `rust/ozma-interaction/tests/ozagia.rs`. At current integrated tree: `CARGO_TARGET_DIR=/applications/data/projects/ozmadev/ozma-sdk-target cargo test --locked` → 3 passed (4 suites); `rustup target add wasm32-unknown-unknown`; `CARGO_TARGET_DIR=/applications/data/projects/ozmadev/ozma-sdk-target cargo check --locked --target wasm32-unknown-unknown` → passed. Initial compile-test exposed rejected `safeGet`; mapping corrected and complete rerun passed. | Does not promote R1/R2: A5 source absent from pinned SDK, provenance/license/two-consumer proof incomplete. |
| Integrated local candidate | `74819644e0ebe571937f43c9e369717e451061d2` (`feat(sdk): tighten cross-profile bindings and evidence`), parent `c2a30fe13dab7721f0ae5307ba1b4d68595d70e8`; docs/evidence commits `06cda0bbe0136e0f8f71d6727322a526ef1ad981`, `28d98c172433c4fcca558915779c8c0962299ea5`, `38c45305efd67c95d306c7e090319b7a1058947f`; A2 crosswalk `9a5bd6731a79f5ef95627034cd7854493f5abb48`; DAG/Q1/browser refresh `21cdde0e23452fb9a5fc224dc7488545067f70c9`; current evidence audit is docs-only. All local on `review/contract-coherence`, not published/tagged/merged; no production pins changed. | G1/G2 and downstream approval gates remain open; current evidence commit is not integrated review approval. |
| P1 documentation | SDK `README.md` and `typescript/README.md` now state that `@ozma/sdk` is not published to public npm and explain local tarball installation from a pinned checkout. `cd typescript && npm --cache ../.npm-cache pack --silent`; `python3 scripts/check-ts-package.py <tgz>`; `python3 scripts/test_release_checks.py package <tgz>`; `npm install --prefix <fresh-temp-dir> <tgz>`; fresh Node import of `HelloSchema` → all passed. Earlier `cd typescript && npm --cache ../.npm-cache test` → build + 31 passed. | P1 remains open: current task/services/device/provider quickstarts, package-link/provenance/migration/deprecation inventory and clean Python install plus historical pin checks need completion. |
| Current-tree verification | At feature head `74819644e0ebe571937f43c9e369717e451061d2` plus portable manifest crosswalk `9a5bd6731a79f5ef95627034cd7854493f5abb48`: TS build/tests 31, package source/release checks and fresh install passed; Rust locked tests 3 and WASM check passed; focused Python core suites and OzmaFS/storage tests passed. At current review head `21cdde0e23452fb9a5fc224dc7488545067f70c9`, after re-audit, Q1 + portable runtime/A2 suites → 17 passed; shared round-trip checker reported all 15 profiles reconstruct/refuse, all interpretation self-reported; browser probe and Wine simulated Dashboard run are separately scoped below. `git diff --check` clean after this ledger refresh. |
| A2 current re-audit | Crosswalk records OS `5f7a9510ee1174eb24115a8eea1e5510b7d6f739`, manifest blob `cb76a1f72e46b0621b4ad7b5172fc58f4a8d450e`, SHA-256 `b2a0b78aed72ac414951a2399e7f156a97ce2fdea19a54ed1028b15d1aee22f6`, SDK pin `86be6a6230b714756cad06b2cd337ea3f339c535`, OS test blob `eb05378f9c436ae48e963bee55eeeb3a3185f20d`, helper blob `22fa2b3a157cc17f73a4a4c0cf9bbae48ec8291a`. Exact-pin OS test → 14 passed; fake-broker CLI fixture → passed. SDK A2 plus runtime suite → 13 passed, including manifest hash/Git-blob pin and schema. Old validators at `86be6a6` and `5a99252` each accepted own fixture + current example + OS manifest; current validator accepted both historical fixtures. `cd ../ozmaos && apps/core-dashboard-cli/test-windows-wine.sh` passed the Windows named-pipe fake fixture under Wine; it is simulated, not native Windows or OS-host qualification. This evidence is schema/translation/fake smoke only. | Candidate SDK upgrade path is not accepted by OS pin helper; native Windows host, live enforcement, lifecycle, receipts, crash/reopen and rollback remain. |
| Browser/WebMCP probe | On current code: `cd typescript && npm --cache /applications/data/projects/ozmadev/.npm-cache test` → build + 31 passed; `python3 conformance/webmcp_browser.py --chromium /home/matt/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome` with Chrome for Testing `159.0.8154.6`: default flags `version=unavailable`; `--enable-blink-features=WebMCP,WebMCPv2` registered one synthetic task, called its handler once and removed the tool on abort (`calls=1`, `remaining=0`). | Browser integration/security, wrong-origin/revocation cases and real Ozagia effect remain unqualified; this does not close A5/Q2. |

For each subsequent result append the source and consumer SHAs, command,
fixture digest, host, verdict, limitations and evidence path. Reopen affected
nodes on semantic drift. On a failed integration gate retain the last proven
tuple and independently rerun its failing consumer before promoting a successor.
