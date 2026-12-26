# The SDK as a graph of contracts

The first question for a contributor should be **what already owns this
distinction?** Before adding a type, find its identity, purpose, structural
rules, operational guarantees, dependencies and known consumers. Before
removing one, explain who would lose a distinction and how to detect it.

## Read a small view first

Start with [SDK apertures](sdk-apertures.md) for a decision-specific view.

From the SDK root, with Python 3.11+ and no network or database:

```sh
python3 -B tools/sdk_graph.py
python3 -B tools/sdk_graph.py --explain org.ozma.resource-lease/1
python3 -B tools/sdk_graph.py --impact org.ozma.service-contract/1
python3 -B tools/sdk_graph.py --json
```

The overview counts nodes and typed edges. `--explain` shows one exact ID,
declared constraints, source and checks. `--impact` returns each potentially
affected node and one shortest step back toward the changed node (`null` at
the root). Registry identities referring to the same file are traversed
together; their names and declared statuses remain distinct. `--json` includes
all indexed relationships, internal reference locations and source SHA-256s.
Pin the checkout and generator revision alongside any exported artefact. Use
the full graph for analysis; do not hand every contributor the whole graph.

Example: a change to `org.ozma.service-contract/1` reaches the registered
Ozagia console contract and its web binding. It also reaches application task
bindings and interface intent through reviewed semantic dependencies. The
resource lease is outside that declared chain. An empty impact result beyond
the root means no **indexed** dependents. External consumers remain unknown
until they supply evidence. No graph edge grants access or approves an edit.
Use the [offline consumer report](sdk-consumer-report.md) to compare supplied
observations with independent expectations at a fixed time.

## Four views, separate truth conditions

| View | Authority | Question |
|---|---|---|
| Definitions | [Registry](../spec/registry.json), native schemas and contracts | Which exact revision, owner, URI, marker and fields exist? |
| Meaning | Profile prose, [reviewed invariants](../spec/meta/invariants.json) and decisions | Why does it exist? Which other contracts does it require? |
| Evidence | Independent vectors, readers, tests and revision-bound receipts | Which property was actually demonstrated, by whom, under which conditions? |
| Work | [Maintenance DAG](sdk-graph-plan.md), Ozagia claims and outcomes | Which change is proposed, blocked, under review or accepted? |

Only the work prerequisites form a DAG. Schema recursion and mutual conceptual
references can be legal. Traverse by stable identity with a visited set.
Reference, semantic dependency, impact and execution prerequisite must not be
silently converted into each other. Keep authored facts in their owning files;
generate views. Avoid a second registry maintained by hand.

## Structural invariants and their limits

`tools/sdk_graph.py` reuses `schema_registry.load_registry` and checks unique
JSON keys, registry IDs, required stewardship, local sources, draft 2020-12
schema inventory, direct discriminator constants, schema references, contract
identity and a web binding's operation names. URI resolution is offline. The
external dialect is a named leaf. Anchors, dynamic references and nested schema
identities require additional resolver work and currently fail closed. Literal
examples are not traversed as schemas. These are structural checks for the
current corpus, not full JSON Schema validation or a compatibility proof.

A rule names an exact schema ID, JSON Pointer, closed record, exact required
field set, selected primitive types, prohibited fields or reference bindings,
meaning, dependencies, explanation and check source. Rule changes require a
reviewable change to the ledger. The first seven protect application invocation,
interface binding and control, lease identity and fencing, embedded enforcement
observation, standalone enforcement event and instruction acceptance. A linked
test is evidence of a place to check; it carries no execution result.

Example: at `ab90466`, `$defs.enforcement` appeared twice. Last-key-wins
readers substituted a standalone event for an embedded observation. The branch
retains `$defs.enforcementEvent` for events and restores the smaller embedded
record. Strict duplicate detection and positive/negative instance tests cover
both positions. Compare any consumers that accepted the former last-key-wins
shape before promotion. Never silently rewrite their stored documents.

| Level | Example | Proof needed |
|---|---|---|
| Record | Lease has a fencing token | Required field, type/reference and boundary vectors |
| Cross-record | Event identifies the containing authority's current lease | Valid join and rejection of a different incarnation |
| Lifecycle | Old generation cannot publish after revocation | Interleaved trace against the real effect owner |
| Representation | A Rust struct and Python reader preserve absence versus explicit empty scope | Both directions, unknown values and a lossy negative case |
| Architecture | Unrelated graph growth does not increase established dispatch work | Fixed workload plus cold cost, steady visits and missed invalidations |

The current tool checks selected records and joins. It does not index all
prose, protobuf field numbers, ABI layouts, Rust structs, language bindings,
production consumers, or runtime evidence. It scans the corpus on each run.
The next work is explicitly tracked below. A semantic or behavioural property
must never be marked proved simply because its record has the right fields.

## Change procedure

1. Pin both source revisions. Inspect the current definition and reverse impact
   on **both** sides; deleted and renamed edges disappear from a new-only view.
2. State the smallest counterexample. Identify the responsible profile, affected
   participants and invariant. Reuse existing vocabulary whenever it suffices.
3. Add a failing vector before changing a rule. Review required/optional fields,
   defaults, units, bounds, encoding and behavioural compatibility separately.
4. Run graph checks and the affected suites. Record unresolved coverage and
   receipts separately. An old reader that ignores a mandatory obligation fails.
5. Update the interpretation or migration plan with owner review. Withhold
   promotion on unresolved mandatory effects. Recompute only invalidated facts
   once incremental indexing has demonstrated parity with full rebuilds.
