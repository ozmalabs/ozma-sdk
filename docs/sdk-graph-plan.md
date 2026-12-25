# SDK graph maintenance · Ozagia delivery plan

Import this file only as `ozma-sdk:meta` using a clean revision-pinned SDK
checkout and the Ozagia v1 portfolio loader. The [graph guide](sdk-graph.md)
defines the existing baseline. `Needs` is a delivery dependency. Schema and
semantic edges stay in the graph. All work is SDK-local, offline and subject
to normal approval, claim, resource and evidence checks. A candidate is not a
dispatch. No other repository, production pin or stable contract is writable.

The checked-in [graph tool](../tools/sdk_graph.py) and [offline tests](../conformance/suites/core/test_sdk_graph.py)
support the G00–G06 records below. G07 needs owner-supplied consumer evidence;
G08 compares pinned revisions independently. A local runner receipt or a
candidate binding is insufficient to update either row. Keep the original
namespace and dependency identifiers when importing this table.

| ID | Needs | Status | Owner | Deliverable and acceptance |
|---|---|---|---|---|
| G00 | — | done | sdk-review | Independently review the initial graph and seven rules. Compare lease observation/event acceptance at ab90466 and the proposed revision. Record affected consumers and the migration decision before promotion. [Offline review and limits](results/meta-G00.md). |
| G01 | G00 | done | registry | Version the graph and ledger formats with offline positive and negative fixtures. Reject ambiguous IDs, unsupported reference scopes, lost aliases, unknown rule attributes and undeclared coverage changes. [Offline checks and limits](results/meta-G01.md). |
| G02 | G01 | done | contracts | Index named record fields and operations with source pointers, optionality, bounds, null/default handling, union branches and discriminators. Compare recursive records without infinite traversal. [Offline coverage and limits](results/meta-G02.md). |
| G03 | G01 | done | documentation | Attach principles, decisions, supersession and exact prose anchors. Report missing rationale and orphan drafts; do not infer dependencies from names or link text. [Offline scope and gaps](results/meta-G03.md). |
| G04 | G02 | done | wire | Add descriptor-derived protobuf and ABI facts. Detect field-number reuse, changed presence, layout and alignment drift per target. Preserve unknown semantics or reject unsupported mandatory data. [Offline evidence and target limits](results/meta-G04.md). |
| G05 | G02 | done | bindings | Compare representative Rust, Python and TypeScript records with the lease and application contracts. Detect rename, enum, range and absent/empty drift using independent reader/writer vectors. [Offline comparison and observed losses](results/meta-G05.md). |
| G06 | G02, G03 | done | semantics | Catalogue cross-record and temporal laws for aperture, grant, session and lease. Reproduce expired evidence, stale writer and invisible observation failures without external effects. [Bounded comparisons and assumptions](results/meta-G06.md). |
| G07 | G03 | planned | consumers | Define owner-published consumer attestations for Studio, Ozagia, OzmaOS and controller. Bind source revision, operation, direction and scope. Missing consumer or stale receipt remains unknown. |
| G08 | G04, G05, G06 | planned | compatibility | Compare two pinned snapshots both ways. Explain field, wire and semantic losses with minimal counterexamples; retain removed nodes in impact and require review for weakened obligations. |
| G09 | G06, G07 | planned | evidence | Join invariant, check, vector and actual result by digest. Distinguish declared, exercised, passed, failed, stale and unobservable. Reject a passing test on the wrong revision. |
| G10 | G08, G09 | planned | tooling | Extend the local views in docs/sdk-apertures.md into source-authorised role projections with migration and coverage evidence. Test hidden dependency, opaque denial, digest, counts, repeated disclosure and revocation. Show permissible evidence paths and unknowns. |
| G11 | G10 | planned | performance | Add incremental dependency invalidation. Compare with full rebuild after add, deletion, rename, negative lookup and revocation. Measure cold and steady costs with 10,000 unrelated nodes. |
| G12 | G10 | planned | ozagia | Export revision-bound task context for Ozagia using the existing instruction map. Include inherited invariants and acceptance checks. No self-approval, synthetic completion, untrusted command execution or pair-specific prompt. |
| G13 | G11, G12 | planned | independent-review | Run a change rehearsal with independent readers, an incompatible fixture and a rollback. Verify no missing affected consumers in the declared scope, publish unresolved coverage and record promotion decision separately. |

Every task supplies an SDK-local diff, reproduction command, one negative
case, observed result, coverage limits and rollback. Use the existing core
conformance environment. Parallel owners work on disjoint paths; the integrator
owns shared schemas, registry and workflow changes. Revalidate blockers with
current CI after each accepted head. Simulation IR remains deferred to Bigville.
