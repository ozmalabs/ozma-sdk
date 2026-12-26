# OzmaDS — SDK contract and conformance roadmap

**Status:** staged proposal from 14 December with partial SDK implementations.
The [code graph draft](../spec/prose/profiles/ozmads-code-graph.md) now links
the schema, operation, vector and [Python binding](../python/ozma_sdk/ozmads_code_graph.py).
Use the [focused tests](../conformance/suites/python/test_ozmads_code_graph.py)
for that slice. The [object](../python/ozma_sdk/ozmads_objects.py) and
[quantity](../python/ozma_sdk/ozmads_quantity.py) modules have separate scopes.
Before marking a gate complete, identify the actual provider, supported
operations, revision and independent reader. A local binding alone says
nothing about remote writes or rollback.

**Design authority:** [draft 1](../spec/prose/profiles/ozmads.md). IDs below are work packages, not claims of completion. Each package ends in a reviewable change with reproducible evidence. D and E numbers are shared milestones with OzmaOS. This roadmap owns portable interface and conformance work; the OzmaOS plan owns host integration and release evidence.

## Target and release cuts

Ship a consumer that can use a local file view, SQLite, PostgreSQL, a non-SQL key/value store and live Ozma telemetry through the same admission and result contract. Demonstrate a useful answer, a correct refusal and a recovery path. Qualify only the advertised operation subsets. A new provider must be addable without modifying core dispatch.

| Cut | Required work | Demonstration | Promotion boundary |
|---|---|---|---|
| Contract preview | D0–D2 | Two independent readers agree on declarations, rejection and vectors | Experimental SDK only |
| Local alpha | D3–D5 | Existing file and item clients coexist with an ODS consumer; local CAS survives restart | Opt-in local operations |
| Federated beta | D6–D10 | One client consumes independent SQL, KV and live sources through local and remote bindings | Selected test deployments; no transparent writable failover |
| Core v1 | D11–D13 plus all preceding gates | Repeatable end-to-end demo, safe downgrade, independent interoperability and fault evidence | Stable core and explicitly listed profile subsets |
| Extension releases | E1–E8 | Each extension passes its own qualification matrix | Separate versioned claims; do not gate core on every backend |

Core v1 includes item read/CAS, read-only FS projection, typed relational scan, KV get and conditional put, series interval/mean, snapshot plus changes on qualified bindings, a computed aggregate, bounded two-source composition and remote operation. Native language execution, distributed transactions, general SQL federation, disconnected mutation, automatic relocation and arbitrary writable projections require separate qualification. The v1 demo uses a fixed composition template, not a general-purpose optimiser.

## SDK work packages

Use the [cross-profile acceptance rules](contract-coherence.md#data-and-device-qualification)
when preparing D1–D10 vectors. The [authority cases](../conformance/golden/authority-boundaries.json)
seed D2 negative-path tests. They exercise fixture decisions, not a D3 provider.

### D0 — Record the compatibility baseline

Pin the integration commit, existing [OzmaFS](../spec/prose/profiles/ozmafs.md) contracts, [storage graph](../spec/prose/profiles/storage-graph.md), [Storage IR](../spec/prose/profiles/storage-ir.md) and [Fabric assurance](../spec/prose/core/fabric-assurance.md) revisions. Compare the downstream FS0 pin `292e4c2` with the integration commit; record additions and incompatibilities. Retain the original storage vectors and run [OzmaFS](../conformance/suites/core/test_ozmafs.py) and [storage query](../conformance/suites/core/test_storage_query.py) tests before extending them. Record profile, operation, host requirements, equality rules, fixture digests and known gaps. Do not reinterpret old identifiers.

### D1 — Freeze the common semantic records (SDK; D0)

1. Add a crosswalk from storage references, graph edges, open contracts, Storage IR reports and Fabric assurance to draft terms. Reuse existing records; version only genuinely new information. Resolve naming, extension namespace, digest canonicalisation, precision/time rules and compatibility policy in a decision record.
2. Author `ozmads` profile and declarations for descriptors, intent, effective plan, handle, scoped point, request, answer, errors, receipt and event. Define explicit variants for unknown, absent, null and redacted. Bind all imported revisions. Specify bounded integer/time encodings and stable identity equality across languages.
3. Define v1 capability sets and operation signatures with exact acknowledgement, cancellation, status and expiry behaviour. Include examples of a minimal read-only provider and a multi-profile provider. Keep the authoring syntax independent of transport encoding.

**Exit:** all imports resolve; round-trip declarations through existing Contract IR without lost obligations. Old declarations still validate; reject unsupported required fields and ambiguous equivalence.

### D2 — Independent conformance harness (SDK; D1)

1. Write deterministic golden traces with synthetic identities, fake clock, fixture data, expected results and allowed nondeterminism. Include refusal and revocation, not just successful payloads. Give each matrix row below a trace ID.
2. Implement an independent reference evaluator for the bounded predicates, intervals, aggregate and result checks; compare with Rust consumers using the same inputs. Add a provider runner taking a manifest and producing machine-readable per-capability verdicts with skips and evidence scope.
3. Add compatibility fixtures for old reader/new writer, unknown optional and mandatory constructors, cross-language timestamps, opaque binary keys and digest equality. Verify examples in both documents against the agreed authoring rules once standardised.

**Exit:** two independent implementations agree; deliberately broken fixtures fail for the expected reason. CI rejects a missing mandatory test rather than reporting a skipped pass.

### D3–D10 — Portable deliverables for each integration gate

| Gate | SDK deliverable | Acceptance evidence |
|---|---|---|
| D3 | Provider binding interface, operation dispatch by declaration, subject-scoped lease and cancellation traces | Same refusal, expiry and release outcomes in-process and brokered |
| D4 | Existing item, entry, pinned read and commit mappings including retry equality | Legacy and ODS clients agree on the reopened head; distinguish conflict receipt retention |
| D5 | Typed expression subset, result batches, credit and cursor contract | SQLite native agreement on nulls, ties, pagination and cancellation |
| D6 | Conditional KV mutation and relational transaction capability fixtures | Independent SQL and KV bindings prove only their advertised scopes |
| D7 | Measurement types, units, clock domains, interval and aggregate vectors | Unequal partitions, missing samples and incompatible quantities evaluated independently |
| D8 | Initial boundary, partition checkpoints, changes, retractions, gaps and closure | Incremental result equals full recomputation at each certified point |
| D9 | Version negotiation and transport-independent observable traces | Old/new peers reject unsupported revisions; carrier changes preserve authority |
| D10 | Two-source plan, point vector, loss and query-relative coverage fixtures | A raw-row fallback is rejected for aggregate-only authority; partial results remain explicit |

### D11–D13 — Publish and maintain

D11: ship a Rust example and independent non-Rust reader plus provider guide. Demonstrate direct and brokered use, unknown outcomes and recovery. A third party must register a profile using only public declarations and vectors. D12: collect the matrix below from real bindings, separating schema, contract, integration and fault evidence. D13: publish immutable revisions, fixture digests, supported tuples, compatibility policy and changelog before downstream pin changes. Stable IDs never alias draft semantics. Keep an old reader in CI for the promised support window.

## Qualification matrix

| ID | Test or fault | Required observation | Gate |
|---|---|---|---|
| Q01 | Unknown dialect, missing import, changed required semantics | Reject or preserve opaque for forwarding only | D2 |
| Q02 | Same name, different identity; policy change between plan/open | No conflation or stale admission | D3 |
| Q03 | Hidden target, predicate, plan or count | Authorised transcript reveals no restricted detail | D3, D10 |
| Q04 | Power cut around local CAS; exact and altered retry | Durable acknowledged bytes; no duplicated effect or key reuse | D4 |
| Q05 | Concurrent page mutation, tied sort, expired or foreign cursor | Stable point or explicit refusal, never silent gaps | D5 |
| Q06 | Native SQL/KV differential checks, lost mutation reply | Native semantics match; uncertain disposition preserved | D6, D9 |
| Q07 | Missing or duplicate samples, incompatible units, late data | Correct population, arithmetic and closure | D7 |
| Q08 | Snapshot race, disconnect, retention overflow, correction | Replay or explicit gap; recomputation agrees | D8 |
| Q09 | Partition, clock advance, peer restart, revoked lease | Stop disclosure, bounded cleanup, no stale continuation | D9 |
| Q10 | Aggregate-only request with unsupported pushdown | Refuse rather than move raw rows | D10 |
| Q11 | Offline member inside/outside target, unknown membership | Coverage reflects the predicate; strict negative claims require proof | D10 |
| Q12 | Fresh client/provider, no broker internals | Interoperable from public contract alone | D11 |
| Q13 | Stress, restore, downgrade, mixed old/new clients | D0 budgets, no lost committed writes, valid rollback path | D12–D13 |

## Extension contracts

Every extension repeats declaration, independent vectors, native evidence and compatibility review. E1 maps object, Git, HTTP, search and workspace identities without merging grants. E2 qualifies Arrow/Parquet codecs and portable plan lowering against native semantics. E3 adds document, graph, array, spatial and vector profiles with domain-specific oracles. E4 specifies writable projection laws and rejection of ambiguous updates. E5 defines continuing obligations and evidence expiry. E6 qualifies collaboration and disconnected invariants. E7 requires portable continuity traces for receipts, generations, feeds and pinned readers. E8 qualifies delegated execution, native effects and planner loss reporting. None is implied by core conformance.

## Research decisions to validate

* [BigDAWG](https://arxiv.org/abs/1609.07548) and [Polypheny](https://docs.polypheny.com/en/latest/tutorials/cross-model): test multiple views and explicit conversions before standardising cross-model syntax.
* [Zenoh](https://zenoh.io/docs/overview/what-is-zenoh/) and [Materialize](https://materialize.com/docs/sql/subscribe): compare live, stored and computed answers; prove the snapshot boundary independently of transport.
* [Wayang](https://wayang.apache.org/docs/introduction/about) and [Dataspace Protocol](https://eclipse-dataspace-protocol-base.github.io/DataspaceProtocol/2025-1): separate agreement, transfer and execution; benchmark movement only after admission.
* [ASAM ODS](https://www.asam.net/standards/detail/ods/), [OPeNDAP](https://docs.opendap.org/index.php/DAP4:_Constraint_and_Query) and [IVOA DataLink](https://www.ivoa.net/documents/DataLink/20231215/REC-DataLink-1.1.html): exercise measurement semantics, array slicing and discoverable related services.
* [Completeness statements](https://www.inf.unibz.it/~nutt/Publications/13-iswc.pdf), [CALM](https://arxiv.org/abs/1901.01930) and [invariant confluence](https://vldb.org/pvldb/vol8/p185-bailis.pdf): distinguish a witness from a complete answer and qualify coordination avoidance per operation and invariant.
* [Relational lenses](https://www.cis.upenn.edu/~bcpierce/papers/dblenses-pods.pdf) and [Rucio](https://rucio.cern/documentation/started/concepts/replica_management): use solvable putback cases and verified placement obligations as extension acceptance tests.
