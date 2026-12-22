# Ozma Data Services (OzmaDS / ODS) — draft 1

**Status:** proposed, 2026-12-14. **Contract family:** `ozma.data`. **Delivery:** [implementation plan](../../../docs/ozmads-roadmap.md). MUST, SHOULD and MAY describe proposed interoperability requirements. No deployed compatibility is implied. Use OzmaDS externally; ASAM ODS is a separate standard.

## 1. Decision and scope

OzmaDS is the Fabric contract for establishing and maintaining relationships with stored, live and computed data. A consumer identifies an outcome and the conditions under which it is useful. A provider or composition supplies a qualified binding. A consumer can change providers **for that intent** without learning their implementation. Native operations remain available through declared extensions.

OzmaDS takes over the general data-service role of OzmaFS. OzmaFS remains the file-oriented interface, with existing identifiers, revisions and clients. No bulk data conversion or namespace change is required. A standalone sensor answering one query, a local SQLite application and a federated analytics service can all participate. No central catalog, controller, OzmaOS installation, common database, universal query language or mandatory data path is required.

| Owner | Owns | Boundary |
|---|---|---|
| Fabric | Identity, discovery, resolution, grants, delegation, admission, assurance, transport selection | ODS supplies data-specific requirements and evidence, never a parallel authority system |
| SDK | Versioned Contract IR declarations, data dialects, profile semantics, test vectors | One observable contract across languages and carriers |
| ODS | Data references, typed views, operations, results, transformations, obligations | Profiles qualify behaviour; a provider need not implement every operation |
| [ChangeIR](change-ir.md), shared by OzmaFS and OzmaDS | Change identity, history and relationships between transitions across domains | Domain profiles define effects; providers qualify observation, retention and recovery |
| OzmaFS | Entries, paths, byte handles, file locks, mounts, editor integration | A file view can refer to a record; a file grant does not grant database access |
| OzmaOS / `ozmad` | Reference broker, process isolation, leases, placement, resource accounting | Uses Storage IR for physical topology; peers can bind directly |

Related SDK drafts: [Fabric assurance](../core/fabric-assurance.md), [service contracts](../core/service-contract.md), [storage graph](storage-graph.md), [Storage IR](storage-ir.md), [OzmaFS](ozmafs.md). Existing pinned contracts govern existing operations. New generic semantics require an explicit revision and mapping before adoption.

## 2. Data model

Reuse the SDK scoped storage reference and logical graph. The graph describes relationships; no per-sample graph materialisation is required. The following are logical fields, not a new wire encoding.

| Term | Required meaning |
|---|---|
| ResourceRef | Declaring identity scope, opaque native identity, kind, validity frame; optional pinned consistency point. Paths, URLs, labels and content hashes alone do not establish continuity |
| Dataset | Resource defining membership rules, schema revision and authority for each write scope. A computed dataset names a definition revision and qualified dependencies |
| Edge | Scoped identity, type, endpoints, validity and provenance. A directory entry, foreign key and `derivedFrom` have different constraints |
| View | Resource plus profile revision and mapping revision; declares authoritative or derived status, selectable fields and update rules |
| Representation | Encoding revision, logical type mapping, framing and applicable integrity/size limits. Arrow, CSV and Parquet are representations, not consistency models |
| Binding | Provider instance, generation, exact declaration, view, supported operations, limits and dependencies. Alternative routes need not imply different resources |
| Point | Issuer, scope, generation, point kind, opaque value, comparison rules and retention. Item revision, transaction snapshot, manifest and stream offset are distinct |
| Relationship | Subject-bound handle, admitted scope, effective contract, dependencies, expiry and optional observation boundary. A handle alone conveys no transferable authority |

One authority or declared coordination protocol MUST decide writes within any overlapping authoritative scope. A replica, index or cache MUST identify its source and verified coverage. Two matching names or values MUST NOT be used to silently merge identities. A multi-source point is a vector of scoped points unless a shared snapshot mechanism is evidenced. Distinct vectors need not be comparable.

### Types and scientific meaning

Describe physical encoding, logical type and semantic meaning separately. Preserve width, signedness, decimal precision/scale, nullability, absent vs null, NaN treatment, text comparison, time scale/zone/precision and schema evolution rules where relevant. Field identity survives renames only by explicit mapping. Unknown semantics MUST NOT default to the consumer's local conventions.

Measurement profiles add quantity, unit identifier, axes, coordinate reference, sampling interval, uncertainty, quality flags, calibration reference and missing-value convention as applicable. A query requiring any of these fails if unavailable. A Celsius-to-Kelvin mapping distinguishes absolute values from differences; compatible units do not make ambient and junction sensors interchangeable. An array slice preserves dimension identity, order, bounds and coordinate mapping. Bulk payloads MAY reference one shared descriptor per batch or relationship.

### Committed decimal quantities

`org.ozma.data.quantity/1` is a narrow, read-only workspace profile. The
[descriptor](../../schemas/display/workspace-offers-v1.schema.json) (`$defs.quantity`)
is embedded in a `quantity` binding and covered by its package pin. Author and
consumer MUST agree on every descriptor field. The versioned `quantity` name
defines meaning in the parties' agreed vocabulary. `unit` and `scope` are
case-sensitive identifiers. Changing the revision, quantity, unit, scope,
precision, scale, signedness, freshness or provenance requires a new match.
An operator explicitly selects the provider and grants remain independently
enforced. Identical descriptors do not establish shared resource identity.

The value is a canonical decimal string or null. Precision is 1–38 total
digits. Scale is an integer from zero through precision minus one. The whole
part MUST have 1 through precision minus scale ASCII digits without redundant
leading zeroes. A positive scale requires a point and exactly that many
fractional digits. Scale zero forbids a point. Only a signed, nonzero value
may start with `-`. No whitespace, exponent, formula, rounding, binary float
conversion or implied unit conversion is permitted. Null means unavailable.

`current` reads the latest committed version at lookup. `committed-cell`
identifies a literal from the primary spreadsheet document; the owner selects
its coordinates. A quantity MAY instead require a `freshness` object containing
an integer `maxAgeMs` (1000–86400000) and exact `quality` (`good` or `verified`).
For timed `committed-cell` readings the binding MUST declare `timestampColumn` and `qualityColumn`
distinct from each other and the value column. All three cells are literals
from the same primary document, row and committed version. Coordinates are
local; the freshness policy is part of the cross-package identity.

The timestamp is a positive canonical decimal Unix millisecond string. A
non-null reading MUST carry integer `observedAtMs`, integer `expiresAtMs`
and the matching quality. The deadline equals `observedAtMs + maxAgeMs`.
Owners and consumers MUST independently require `observedAtMs <= now <
expiresAtMs`. An unavailable observation returns null. The conditional cursor
includes each timed binding's ID and visible timestamp or null, so a deadline
can change the response without an edit. Timed readings use periodic conditional
refresh and local display expiry. A 204 response MUST NOT reset the deadline.
Timestamps and quality are owner assertions. This profile assumes synchronized
clocks and supplies neither calibration evidence nor independent sensor verification.

### Published observations and bounded statistics

`provenance: "publisher"` requires a `publisher` identifier, `retention` (`"latest"` or an integer from 2 through 256)
and a bounded freshness object. The binding has one target and no cell or
document coordinates. Its source and target identify required local grants.
An authorized route may supply an exactly matching descriptor. The two
provenance modes are distinct; neither silently substitutes for the other.

The owner accepts a publish-only credential for one principal, package pin,
workspace and binding. The submitted fields are `publisher`, `value`,
`observedAtMs` and `quality`. Authorization, freshness, canonical decimal
validation and strictly increasing timestamp checks precede replacement in
one write transaction. The owner increments a binding-local version and
retains the latest sample across credential changes. The observation version
is independent of document versions. Conditional cursors cover this version
and the currently visible timestamp. A native owner may wait for a change up
to the earliest applicable observation, credential or request deadline.

Integer retention N additionally preserves the last N accepted samples per
principal, package pin, workspace and input binding in publication order.
Replacement, insertion and eviction MUST be atomic. Rejected publications
and credential rotation do not advance the window. A derived binding names
its raw publisher binding in `input` and MUST match its source, target and
measure except for the extra `statistic` field. That field is part of the
offer and MUST be `minimum`, `maximum`, `mean`, `outside-count` or
`sustained-outside`. Derived bindings are read-only.
By default they return null until N samples exist and whenever the newest sample is
unavailable. Their version, observation time, quality and expiry follow the
newest sample. The arithmetic mean weights samples equally and rounds once
to the declared scale, ties to even. Default membership has no time cutoff. A remote
input requires separately authorized owner-side statistics; a consumer MUST
NOT substitute local history or infer samples from polling.

### Elapsed observation windows

A statistic MAY specify `window: {durationMs, minSamples}`. Both fields are
integers. Duration D is 1000–86400000 milliseconds and the minimum is 1–N.
The window is part of the offered measure and MUST match exactly. The raw
input omits `window` and `statistic`. At evaluation time T, include accepted
observations with timestamps in `(T-D, T]`, equally weighted. Return null if
the newest sample fails freshness, fewer than `minSamples` remain, or any
evicted sample belongs to the interval. Since accepted timestamps strictly
increase, the most recent eviction timestamp suffices to detect truncation.
This policy asserts a sample count, not continuity or sampling cadence.

For a valid result, `sampleCount` gives cardinality, `firstObservedAtMs` is
the earliest included timestamp and `observedAtMs` is the latest. The deadline
is the earlier of newest-sample expiry and `firstObservedAtMs + D`. Consumers
MUST check the declared count bounds, timestamp ordering and deadline. Cursor
identity covers window membership as well as publication version. A deadline
can change the result without a write; a native watch can also wake when a
discarded sample leaves the interval. No discarded values need to be stored.

### Sampling gaps, exception counts and sustained excursions

An elapsed window MAY additionally require integer `maxGapMs` G from 1 through
D. The first timestamp MUST be within G of the left boundary. Successive
timestamps MUST differ by at most G. The newest observation expires at its
timestamp plus G, even if its ordinary freshness deadline is later. The
earliest applicable deadline wins. Missing coverage yields null. The owner
checks every interval; the consumer checks the visible endpoints and deadline.
This requirement concerns accepted observations, not sensor availability
between them.

`outside-count` and `sustained-outside` require a `range` with exactly `lower` and `upper`, canonical
decimals in the input representation with lower ≤ upper. The raw binding
omits `range`. For `outside-count` only samples strictly below or above those bounds count.
The result MUST be a canonical unsigned integer string no greater than the
number of contributing samples. A valid zero is distinct from null. The
measure describes the inputs; the result unit is samples. Both range and
gap policy participate in exact offer matching. No alarm or write action is
implied by a nonzero result.

`sustained-outside` MUST have an elapsed `window` with `maxGapMs` and
`minSamples` of at least two. Apply freshness, retention and coverage checks
first. Insufficient evidence yields JSON null. Otherwise return JSON true if
every qualifying observation is strictly below `lower` or every observation
is strictly above `upper`; return JSON false in all other cases, including a
mixture of opposite excursions. Strings and numeric substitutes for booleans
MUST be rejected. The source unit applies to the bounds, not to the boolean.
The result is recomputed from the current window and has no latched state or
external effect. A transition to false does not establish equipment safety.

### Owner-local publication incidents

A local publisher `sustained-outside` binding MAY include an `incident`
object with `schema: org.ozma.incident/1`, `trigger: publication`,
`acknowledgement: explicit`, integer `retention` in 1..64 and optionally
`response` as defined below. No other keys are permitted. This policy
belongs to the pinned composition and MUST NOT enter a delegated offer.
Neither the input nor this derived binding can be routed to another owner.

For each principal, workspace, package pin and binding, the owner MUST
evaluate the post-publication window atomically with acceptance. True opens
one incident if none is open; false recovers the open incident; null preserves
state. Reads and clock changes produce no transitions. Opening and recovery
use the triggering observation's timestamp and input version. The opening
version is the incident ID within this scope. Keep the newest `retention`
records, regardless of acknowledgement, and expose only the latest in the
local reading. Delegated readings and their cursors MUST omit incident state.

Acknowledgement requires the current workspace and both document grants plus
an explicit principal, pin, workspace and binding grant. Only the latest ID
may be acknowledged, open or recovered. Record the first acknowledgement
using owner time and preserve it on retries and recovery. A new incident
starts unacknowledged. Local conditional reads MUST reflect incident changes
and acknowledge permission. No external operation is authorized by this policy.

### Local maintenance register

The optional incident `response` MUST contain exactly these fields, plus
the optional `queue` policy defined below:

```json
{"schema":"org.ozma.incident-response/1","on":"open",
 "operation":"request-maintenance","provider":"local-register"}
```

Opening an incident is the only trigger. The owner MUST check a distinct
response grant for the principal, workspace, package pin and condition binding
and current workspace and document authority. With authority, append exactly
one request to the local register. The scoped incident ID identifies the
request. The local incident's `maintenance` receipt contains `status` equal
to `requested`, integer `id` and `requestedAtMs` from the owner clock. Without
authority, record only `{"status":"withheld"}` and create no request. Without
the declaration, omit `maintenance` entirely.

Publication, incident creation and the register decision MUST commit or roll
back together. Later publications for the same incident, acknowledgement,
recovery, reads, restarts and changes of permission MUST NOT repeat or revise
the decision. A recurrence gets its own ID and authority check. Remove the
register entry when its incident is evicted. The register is bounded evidence
of local recording; it provides no durable external dispatch, assignment,
execution, repair approval or completion guarantee. Delegation MUST omit both
decisions and requests.

### Local maintenance queue

`response.queue` opts into durable work in the current owner installation.
Require `schema: org.ozma.maintenance-queue/1`, optional `dispatch` and four integers:
`capacity` (1..256), `leaseMs` (1000..300000), `maxAttempts` (1..10) and
`retryMs` (1000..86400000). A granted registration creates one pending job
in the publication transaction. Its identity is the principal, workspace,
package pin, condition binding and opening version. A withheld response creates
no job. Incident eviction, recovery and acknowledgement MUST NOT delete work.

Capacity includes terminal receipts. At capacity, replace only the oldest
terminal job by opening version. If none is terminal, preserve all work, accept
the registration and expose `full` for that incident. There is no deferred
enqueue for overflow. The latest local incident exposes `job` with `state`,
`attempt` and nullable `finishedAtMs`. Delegated readers MUST receive no job
information. Lease credentials MUST NOT appear in readings or job listings.

Only trusted local workers with current response authority may claim or
finish. Atomically claim the earliest eligible pending job (tie by ID),
increment its attempt and issue a fresh private token. Only that attempt's
token can finish a running lease before its deadline. Repeating a completed
receipt with the matching token is idempotent while retained. Explicit retry
returns to pending after the declared delay, or fails at the attempt limit.
At the deadline assume an unknown outcome. Never automatically reclaim such
work. A trusted operator must reconcile before choosing completed, failed or
retry. Unknown jobs count toward capacity. Completion is an operator or
worker assertion; this contract never authorizes a physical intervention.

An operator MAY delegate claim and finish on a single queue using a named,
expiring bearer credential scoped to principal, workspace, pin and binding.
The owner MUST derive scope from the credential, recheck live authority and
bind the lease to that issuance inside the queue transaction. The lease token
alone MUST NOT authorize completion of delegated work. A replacement credential
for the same name cannot complete a previous attempt. A new claim after a
retry replaces the association. Scope withdrawal invalidates credentials;
credential loss never implicitly retries an operation. Listing and unknown
outcome resolution remain local. See the [worker protocol](../../../docs/delivery-ui.md#delegate-maintenance-to-a-named-worker).

For recoverable claims, submit exactly `sequence` (integer 1 through 2^53−1)
and `token` (32 fresh random bytes encoded as 43 unpadded base64url characters).
Persist both privately before transmission. The token becomes the lease secret;
the owner stores only its digest. Sequence numbers start at one per credential
issuance and advance by one, including empty polls. A matching repeat MUST
return the original still-active lease or the original empty result. A stale
sequence, conflicting secret, skipped sequence, expired replay or advance
while the previous lease is running MUST fail with 409. No replay can renew
the lease. Legacy `{}` claims retain their earlier behavior.

Record the latest decision and its finish receipt atomically with their
respective queue transitions. Recheck live authority on every request. Until
the next sequenced claim, the same credential, pin, job, token and outcome
MUST replay the saved receipt without changing work, including a retry since
claimed by another worker. Conflicting outcomes MUST fail. Retain at most one
recovery record per credential and remove it on credential deletion. This
protocol does not establish whether an external operation actually occurred.

### Provider-bound service requests

The optional `org.ozma.maintenance-dispatch/1` policy binds the queue to
`record-service-request` with `accepted` evidence and provider `local-ledger`,
`remote-ledger` or `ozagia-console`. Require the ordered controls `suspend`, `resume`, `cancel`,
`maxConcurrent` 1..8, `maxPerRun` 1..16 and `receiptCapacity` 1..1024. The
capacity applies to both ledger providers. A provider must advertise an exact
`org.ozma.maintenance-provider/1` match on provider, operation and evidence.
Reject generic worker claims for these queues. Recheck separate execute and
control grants against the current principal, workspace, pin and binding.

Creation assigns a persistent random 64-hex operation ID. An
`org.ozma.maintenance-operation/1` descriptor includes that `id`, `pin`,
positive `job`, `provider`, `operation` and `evidence`. A provider must use
the ID for deduplication. `org.ozma.maintenance-receipt/1` contains matching
`id` and `provider`, `status: accepted`, a 1..128 character `reference` and
positive `acceptedAtMs`. Reconcile ambiguous effects by lookup only. The
owner checks the lease revision before committing a receipt. Suspension and
cancellation cannot interrupt an in-flight effect. A suspended job may resume
or be cancelled. A cancelled job is terminal and eligible for slot reuse.

For `local-ledger`, the canonical descriptor is UTF-8 JSON with lexicographically
ordered keys and no insignificant whitespace. All fields in this profile use
ASCII strings or positive integers. The receipt reference MUST equal the
lowercase hexadecimal SHA-256 digest of those bytes. On reconciliation, the
stored descriptor MUST match the expected operation, including job and pin.
A mismatched descriptor or reference leaves the outcome unknown. A lookup
must never consume a new submission attempt. Ledger capacity counts retained
operations independently of owner queue eviction.

### Remote ledger protocol, version 1

Use HTTPS, permitting HTTP only on literal 127.0.0.1 with an explicit port.
Do not follow redirects. POST JSON with `Authorization: Bearer <secret>`,
`X-Ozma-Action: 1` and a single Content-Length. Limit requests to 1024 bytes
and successful JSON responses to 4096 bytes. Credentials are provider-issued,
expiring and revocable, scoped to the package pin. Protocol versions are carried
in the capability, operation and evidence schemas.

* `/provider/capabilities` takes `{}` and returns the provider advertisement
  plus `pin`, `capacity`, `remaining` and `installation` (persistent random
  64-character lowercase hex ledger identifier). Persist this identity on first
  authorized dispatch per principal, workspace, pin and binding. Reject changes
  before claiming or cancelling work. Require exact scope and capacity;
  remaining is a snapshot, not a reservation.
* `/provider/lookup`, `/provider/submit` and `/provider/cancel` take the full
  operation descriptor. Use the same canonical reference rule as local ledgers.
  Lookup of an absent record returns 204. A conflicting descriptor returns 409.
  A full store rejects new registrations with 507. Reject out-of-scope pins.
* Serialize submission and cancellation in the provider database. Commit the
  first decision before reporting success. All later matching requests return
  the original decision (200). Cancellation evidence uses the receipt fields
  with schema `org.ozma.maintenance-cancellation/1`, status `cancelled` and
  positive `cancelledAtMs` replacing `acceptedAtMs`. Preserve either decision
  independently of owner retention. Never infer cancellation from a timeout.

### Evidence distribution and planned transfer

`org.ozma.provider-evidence/1` is the `provider-evidence` resource of a pinned
read-only OzmaPack image. Its `metadata` fixes installation and remote capacity;
`before` and `after` are SHA-256 hex digests over canonical JSON maps from
operation ID to a pair of canonical descriptor and receipt strings. `edits`
uses OzmaDelta JSON differences: single ID path, empty before list, one after
value. Reject replacements, deletions, unknown bases, invalid decisions and
results exceeding the ledger capacity. Commit only an exact result or verify
an already-applied identical increment. The package pin must be trusted.

`org.ozma.provider-transfer/1` records the original installation, prepared
destination nonce, device and inode, decision count and canonical map digest.
Commit source retirement and revoke all provider credentials before copying
the final snapshot. Only the designated prepared database may activate the
verified snapshot. Require fresh destination credentials. Failed transfers
must preserve the fence and be resumable against the same target. The profile
does not authorize disconnected promotion of an evidence copy.

## 3. Contract surface

Register exact declarations in existing Contract IR. A conforming binding MUST provide authorised description, intent admission, at least one data operation, cancellation and terminal status. It MAY inline admission and release for a single operation. Persistent relationships additionally implement renew and close. Discovery can be local or through Fabric; knowing an identifier is sufficient to request resolution. No operation is implicitly granted by another.

| Family | Input → output | Semantics |
|---|---|---|
| `describe` | scoped reference → filtered descriptor | Exact profiles, schema references, capabilities, limits and supported representations; no invocation grant |
| `plan` | intent → candidate report or refusal | Optional preflight; redacted, time-bounded, no data mutation or reservation by implication |
| `open` | intent + optional accepted report → relationship + effective report | Revalidate dependencies; acquire declared leases and establish requested observation boundary |
| `execute` | relationship + operation revision + typed arguments + request ID → result stream | Validate operation, scope, budgets and current authority before effects and delivery |
| `observe` / `resume` | relationship + selection + start or checkpoint → event stream | Snapshot, changes, progress and explicit discontinuities as qualified below |
| `status` / `cancel` | subject-scoped request ID → known disposition | Cancellation stops future work where possible; does not imply rollback |
| `renew` / `close` | handle + expected generation → effective lifetime or release | Renew re-evaluates admission. Close is idempotent within the handle scope |
| `maintain` | desired state + scope + lifetime → obligation reference | Optional persistent service, independently observable and cancellable |

### Capability descriptor

Each advertised capability binds `(profile revision, operation revision, target scope, argument domain, result schema, limits)` to specific semantics. Qualify predicate support, ordering/ties, isolation, conflict handling, atomicity domain, durability acknowledgement, replay, mutability and time as applicable. Mark native, composed or emulated behaviour and dependencies. Unknown is distinct from unsupported; neither satisfies a requirement. A statement of support is not evidence of a guarantee.

Consumers MUST pin compatible declarations and schemas for an admitted operation. Unknown required constructors, loss of a constraint or incompatible evolution fail closed. Forwarders MAY preserve unrecognised IR intact. Optional additions are ignorable only under the pinned dialect's compatibility rules. Never silently reinterpret an in-flight operation after schema change.

### Profiles and release boundary

Profiles compose independently. Names below are proposed SDK aliases, not replacements for published identifiers. A provider advertises operations individually; e.g. a relational scan does not imply SQL, joins or transactions.

| Profile | Minimum useful operation and distinguishing semantics | Track |
|---|---|---|
| `item`, `fs` | Read a pinned item / resolve entry and range; preserve item revisions, native names and open rules | v1 bridge |
| `relational` | Typed scan with projection; qualify keys, predicates, nulls, collation, order and snapshot scope | v1 |
| `kv` | Get by typed key; distinguish missing from null; qualify conditional put, partition and expiry | v1 |
| `timeseries` | Series selection and interval scan; define event clock, duplicate identity, units, late records and window rules | v1 |
| `stream`, `log` | Observe scoped ordered changes / tail records; partition, retention, gap and replay rules | v1 subset |
| `computed` | Evaluate a pinned definition over declared input points; determinism, provenance and refresh policy | v1 subset |
| `document`, `graph` | Read field paths / traverse typed edges; preserve absence, cardinality, cycles and traversal bounds | extensions |
| [code-graph](ozmads-code-graph.md) | Project an exact retained program revision; preserve ordered syntax ownership, source bytes, authority and point identity | draft extension |
| [ChangeIR history exchange](change-ir.md#common-history) | Exchange a retained history with ordered parent edges and result points; initial mappings cover Git and code graphs | draft capability of the shared model |
| `object`, `repository`, `http`, `search` | Range/version, native history, variant-aware resource, ranked lookup; retain existing SDK profile semantics | extensions |
| `array`, `spatial`, `vector` | Slice axes, select geometry, find neighbours; coordinates, metric, exactness, recall evidence | extensions |
| `native` | Provider-qualified language and revision, typed parameters, effect classification, budgets and result contract | opt-in extension |

NoSQL is a family of behaviours. A document service and a partitioned key/value service need not share a mutation model. A domain profile MAY add operations via a versioned declaration with semantic vectors, without changing core. Native execution requires its own authority and enforceable bounds; reject opaque operations whose effects cannot be admitted.

## 4. Intent, admission and lifecycle

An intent names a target or authorised selector, operation and parameters, required semantics, optional ranked preferences, allowed degradations, evidence conditions, budgets, lifetime and failure policy. Defaults: no weakening, no implicit export, no implicit persistent copy, no unbounded fan-out. Apply tighter provider/policy limits. Example authoring form (illustrative references, not credentials):

```yaml
target: {scope: lab-a, id: gpu-readings}
profile: timeseries/1
operation: mean/1
arguments:
  series: gpu-junction
  interval: ['2026-12-14T10:00:00Z', '2026-12-14T11:00:00Z']
  weighting: per-sample
  unit: Cel
require: {execution: at-source, disclosure: aggregate-only, coverage: complete}
prefer: [native-aggregation]
budget: {deadline_ms: 2000, result_bytes: 4096}
lifetime: single-operation
on_failure: reject
```

1. Resolve the target within the caller's discovery aperture. Freeze the requested population or specify how membership changes. Resolve schemas and candidate bindings separately from routing.
2. Construct bounded candidate plans. Include conversions, temporary storage, caches, intermediate transfers, observation and cleanup. For every step check **possible**, **permitted**, **guaranteed** under the stated assumptions, expiry and budget. A delegated grant cannot widen the original one.
3. Produce a Storage IR-compatible translation report per candidate: exact intents, bindings and generations, policy revisions, dependencies, evidence and validity, preserved/emulated/changed/unrepresentable/unknown properties, residuals, operational costs and effective scope. Reject required loss. Apply optional loss only under named fallback terms. Rank admitted plans only.
4. Bind any required acceptance to the immutable report digest and exact inputs. Recheck before effects. A changed dependency invalidates reliance on the old report. No interactive approval is required where policy already authorises the exact outcome.
5. During operation track lease, policy, evidence and provider generation. On loss of a required property stop affected disclosure/effects, settle outstanding operations, then suspend, terminate or explicitly renegotiate. A substitute must meet continuity, point, receipt and fencing requirements before resuming.

`opening → active → suspended → active` is permitted after revalidation. `opening`, `active` or `suspended` can terminate through `closing → closed`; expiry and revocation are terminal reasons. Once closed, use a new open. Bound outstanding work, release reservations and invalidate cursors on scope loss. Revocation cannot recall already disclosed bytes. Offline operation requires an explicit bounded offline grant and compatible revocation assumptions.

## 5. Execution and transformation

The initial portable expression subset is typed scan, field projection, equality/range predicates, half-open time interval `[start,end)`, grouping and count/sum/mean. Pin comparisons, overflow, rounding, null handling and ordering. For the reference mean exclude nulls, return null for zero valid samples, report valid and missing counts and combine compatible partial sums/counts, never unweighted means of partitions. Duplicate handling must precede aggregation. Floating-point tolerance is explicit; require compatible arithmetic or reject. No inference of event-time completeness from row count alone.

Query language, logical operation, data model, physical representation and engine are independent. Pushdown requires equivalent semantics. Residual evaluation requires authorised access to all intermediate data and adequate coverage. For aggregate-only access reject raw fallback; disclosure policy also applies to small groups, repeated queries and metadata. Use trusted named aggregate releases or a qualified disclosure control when required. No universal privacy guarantee follows from aggregation.

Each transformation names its version, input/output contracts, preconditions, determinism, authority, execution location, identity mapping, cost, preserved properties and loss. Compose reports transitively. A projection is read-only unless a putback contract identifies writable fields, keys, omitted-state handling, base point, conflict policy and authority. Under declared equivalence, `put(s,get(s)) = s` and `get(put(s,v)) = v` for valid states and accepted views. Refuse ambiguous changes or stale bases. A CSV export alone cannot authorise table replacement.

## 6. Results and observation

Every result binds a request, declaration, effective report and schema to scoped source points, provenance, freshness, coverage, quality and terminal disposition. Provide authorised summaries or resolvable scoped references. Never leak hidden membership through counts, plans, errors, cursors, metrics or provenance. Integrity evidence covers the exact representation it describes.

* **Coverage** is `complete`, `partial` or `unknown` relative to the requested population, predicate, interval and point. Record the basis and known gaps if disclosable. Completeness needs positive evidence; discovery success, silence and empty pages are insufficient. Missing providers outside the requested scope do not imply partial coverage.
* **Finality** is `provisional` or `final` under a named closure rule. **Exactness** is separate: an approximate result can cover all inputs. A final negative answer requires sufficient closure. Corrections after a declared boundary require the profile's correction or integrity-failure protocol.
* **Delivery** uses bounded batches, demand/credit or equivalent backpressure, cancellation and a terminal frame. An interrupted stream is not success. Pages bind subject, query, schema, ordering, point, generation and expiry. Stable pagination needs deterministic ties or equivalent pinned cursor state. No silent truncation. For strict consumers buffer until certified or mark preliminary data unusable as a final answer.

Observation events are `snapshot`, `boundary`, `insert`, `remove`, `replace`, `progress`, `gap`, `end`. Profiles declare the supported subset, event IDs, order domain, replay window, correction rules and delivery semantics. A gap-free open MUST couple a snapshot at P to changes after P without a race, e.g. an atomic snapshot/feed cut or retained log with proved reconciliation. Otherwise advertise best-effort observation only. A checkpoint binds the selection and scope to the last processed position per partition. Acknowledge after applying changes; replay may duplicate events. Do not claim exactly-once effects without a coupled sink protocol.

Distinguish event time, ingestion time, commit position and processing progress. A progress frontier closes only the declared domain; a log offset alone does not close an event-time window. On retention loss, overflow, epoch mismatch or incomparable positions emit a gap and require resnapshot or terminate. A mandatory no-gap relationship cannot silently restart at latest.

**Example:** for the intent above, three valid readings 40, 42, 44 °C at a verified closed source point yield 42 °C, coverage complete, final, with authorised evidence references. If a required partition is unavailable and no equivalent replica is proven, return `incomplete`, not 42. A different intent allowing partial answers can receive 42 labelled partial, with no inference about the missing values.

## 7. Mutations, recovery and obligations

Mutation contracts name the write scope, precondition, isolation, writer generation, durable acknowledgement point, conflict behaviour and retry horizon. Bind request identity to subject, authority scope and operation; compare exact semantic request content including target, payload digest, preconditions and contract revision. Preserve existing OzmaFS equality rules. An exact retry within the declared window returns the durable receipt without reapplying effects; changed content under the same key is a conflict. Do not promise this mode unless effect and receipt are atomically committed or recoverably coupled.

Dispositions: `not-applied`, `pending`, `committed`, `unknown`. After reply loss, cancellation or expiry, query authorised status at the original authority before any unsafe retry. Unknown is not rollback. A new provider must prove receipt continuity and fence old writers before writable handoff. No cross-provider atomic commit by default. Staged multi-step work must expose partial outcomes and any compensation as new effects. Disconnected writes require specified operations, invariants, merge rules and evidence that reconciliation preserves them, or reserved rights/coordination.

An obligation records desired state, scope, accountable actor, admission, evidence freshness, observed state, remediation permissions, cost ceiling, expiry and cancellation effects. Report `pending`, `satisfied`, `degraded`, `unknown`, `expired` or `cancelled` separately from acceptance. Count verified replicas of the right point in the required failure domains. Expired evidence cannot establish satisfaction. Ending an obligation does not authorise deleting data.

### Optional quorum-backed maintenance registration

An installation in this mode binds one package pin, fixed capacity, owner ID and
monotonic epoch. The initial epoch is 1. Promotion MUST compare the prior state
revision, increment the epoch by one and preserve capacity, usage and decisions.
Registration and cancellation MUST atomically compare the active state revision
and absence of the operation ID, store the descriptor and receipt, and advance
usage. Lookup uses linearizable reads. A matching retry returns the first
decision, including cancellation; a different descriptor conflicts. A missing
quorum cannot authorize local fallback. The per-site credential database is
outside the decision history and MUST NOT be promoted as a replica. Acceptance
confirms registration only. Actual maintenance requires separate evidence.

## 8. Interoperability gates

Errors carry stable category, affected scope if disclosable, disposition, retry conditions and optional evidence reference. Categories: `unavailable` (including undisclosable targets), `denied` where permitted, `unsupported`, `unverified`, `stale-binding`, `conflict`, `incomplete`, `gap`, `budget`, `expired`, `cancelled`, `integrity`, `internal`. Hide diagnostic distinctions outside the caller's aperture. Retry guidance never overrides mutation disposition.

Conformance is reported per declaration revision, profile, operation, binding generation, environment and guarantee. Distinguish schema-valid, contract-tested, native-integrated and fault-qualified. Passing a mock never proves durability, offline safety or distributed continuity. See the [SDK qualification matrix](../../../docs/ozmads-roadmap.md#qualification-matrix).
