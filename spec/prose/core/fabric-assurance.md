# Ozma Fabric: relational fulfillment and assurance contracts

**Draft architecture for SDK integration · 2026-12-07.** This document defines
requirements and qualification targets. Graph grammar, proof rules and wire
encodings are not standardized by this draft.

## Fabric and fulfillment

The Fabric is the distributed graph of identities, capabilities, resources,
transports and relationships. Peers can fulfill an operation without a
controller. The intent names the outcome, target and constraints; a controller,
when present, can assist resolution, planning or observation. A [service
contract](service-contract.md) defines the observable interface. An assurance
contract bounds a particular fulfillment of an operation on that interface.

No namespace or carrier is privileged. DNS, onion names, private aliases and
negotiated references can coexist. Identity need only be stable over the frames
that rely on it. Carry continuity evidence when translating a referent across
frames; matching labels alone is insufficient. Keep identity resolution,
discovery and routing distinct even when evaluating them together.

Possible relationships include Ethernet, IP, radio, SMS gateways, USB, CAN,
SPI, I²C, PCIe and shared memory. Frames may be implicit in the medium,
negotiated by peers, or imposed by an external interface. A request for a
confidential transfer need not prescribe the mechanism used to fulfill it.

### Local IPC and zero-copy payloads

The Fabric MUST allow additional IPC mechanisms through adapters. Represent
each endpoint and its capabilities once in the graph. An application requests
an operation or a scoped byte, message or buffer channel. It need not know
which adapter serves the peer. Local fulfillment MUST be possible without
an IP round trip, controller relay or serialization of an already compatible
payload. An opaque channel requires its own grant; it conveys no implied right
to call other services or tunnel a host bus.

Examples include Unix sockets, named pipes, D-Bus, shared-memory rings and
device buffers. Separate control from payload movement. A D-Bus adapter can
bind an approved destination, object, interface and member to a service operation
and transfer a descriptor where supported. A consumer can then read a sealed
memory object or import a DMA-BUF directly. Neither D-Bus nor a particular
kernel facility is required on every host. Never transmit a raw pointer or
local descriptor number as a portable reference. A boundary crossing needs
an explicitly admitted export/import or a compatible transfer of the data.

**Prefer zero payload copies by default** wherever compatible with mandatory
assurances and resource constraints. Among eligible paths prefer direct use
of producer storage, then minimize copied bytes, including staging, conversion
and readback. Report why a copy was necessary. If zero-copy is mandatory for
a specified segment, refuse an unverified path or a copying fallback. Preserve
operation identity, ordering, backpressure and completion semantics on a switch.

Bind each shared allocation to its owner, granted consumers, access rights,
byte ranges, format, generation, [resource lease](resource-lease.md) and
lifetime. Enforce bounds at the mapping boundary. Synchronize publication and
reuse with explicit ownership transitions and completion fences. After expiry,
revocation or peer loss stop new access and fence reuse until outstanding users
are drained. Closing a descriptor does not revoke existing mappings. Reject
sharing if the required isolation or revocation cannot be enforced; retain the
resource charge until reclamation is confirmed.

Measure copies and bytes per segment from producer to consumer, separately
from control messages. Record storage identity, synchronization, conversions,
fallback reason and unobserved stages. A descriptor handoff alone cannot
establish end-to-end zero-copy. These are draft requirements; adapter support
and copy counts require evidence on each target.

## Admission and aperture

Bind the operation and scope to mandatory assurances, preferences, resource
budgets, evidence conditions, failure policy and lifetime. For each candidate
evaluate three separate questions:

1. **Possible:** do the capabilities, links and resources support the operation?
2. **Permitted:** do current grants authorize all steps, including discovery
   and disclosure, in their respective scopes?
3. **Guaranteed:** for each required property, is there adequate evidence under
   the specified assumptions, observer model, dependencies and expiry?

Admit only candidates in the intersection, within budget. Rank preferences
among admitted candidates. A required but unverified property prevents admission;
reject, suspend or seek explicitly authorized renegotiation. The request itself
supplies no evidence. A mechanism being present supplies no automatic guarantee.

The established **limiting aperture** bounds what the relationship can perceive,
disclose, authorize, guarantee and execute. Track its dependencies. Intersect
constraints safely; a delegate cannot enlarge the grantor's scope. Narrowing,
renewal, revocation and renegotiation remain subject to authority and the
mandatory guarantees. Enforce the current aperture at execution boundaries;
an old planner approval cannot authorize work after expiry or revocation.

### Cost of switching

Evaluate transitions from the **current state**, not just candidate routes in
isolation. Record the setup delay, displacement of existing activity, resource
or monetary cost, audience disruption, reversibility, and effort to restore
the previous state where relevant. The affected user or mesh can tune how
these costs are weighed. A low-cost transition for one person or device may
be disruptive in a shared room. Unknown restoration or interruption cost
must not be treated as zero.

Use this assessment both when choosing an initial effect under uncertainty
and when replacing an active route. A small quality improvement need not
justify interrupting an established route. Preserve the selected subject
and authorization on a switch; avoid repeated switching when evidence
fluctuates. The draft does not prescribe a cost metric or hysteresis algorithm.

## Assurance dimensions

| Dimension | Distinctions the contract needs to express |
|---|---|
| Delivery | Latency, loss, ordering, duplicates, recovery and expiry |
| Completion | Accepted, transferred, visible, executed, persisted or committed; whose observation establishes each |
| Confidentiality | Content exposure separately from timing and volume exposure |
| Integrity | Corruption, authenticity, tampering and replay |
| Authority | Operations, delegation bounds, revocation and enforcement scope |
| Anonymity | Sender, recipient, relationship, unlinkability, unobservability, location, membership and discovery privacy |
| Availability | Failure tolerance, continuity and recovery time |
| Resources | Bandwidth, latency budget, compute, memory, storage, energy and money, including standing reservations |
| Evidence | Source, scope, freshness, assumptions, confidence, verification status and dependencies |

Keep requirements, mechanisms, evidence and limitations separately inspectable.
A single security score cannot replace these dimensions. Physical isolation,
encryption and monitoring support different claims under different threats;
detection of interception does not prevent disclosure. Constant-rate encrypted
frames can conceal useful-traffic timing and volume on an observed link only
when useful and dummy traffic have indistinguishable size, treatment and
observable behavior. Charge the reservation even when idle. Such a claim does
not cover endpoint identities, other links, side channels or correlation.

For each anonymity property state whether it is required, preferred or
unconstrained. Identify observers (neighbors, relays, destination, operators,
passive or active observers and coalitions), their capabilities and history.
Specify disclosure bounds across naming, discovery, negotiation, authorization,
routing, execution, acknowledgement, logging and retention. Record assumptions,
freshness, estimated versus demonstrated protection, allowed relay choices,
latency, cover traffic and resource limits. Pseudonyms, onion routing, mixes,
private discovery, batching, delays and cover traffic are candidate mechanisms.
Account for anonymity-set size, common relay ownership, collusion and correlated
observations over time before attributing an end-to-end property.

## Composition and execution

Resolve the intent within discovery privacy limits. Evaluate candidate subgraphs,
reserve resources, negotiate the aperture and frame, and install local state.
Dimension-specific composition must account for cumulative latency, contention,
shared failures, correlated observers and end-to-end versus hop protection.
Account for store-and-forward expiry, disconnection, retry safety, uncertain
completion and the cost of switching paths. Hop claims alone establish no
end-to-end claim. Monitor dependencies during use. Report completion at the
level evidenced, recover or suspend on change, release reservations and retire
state and sensitive evidence according to retention policy.

Distinguish the stable end-to-end operation from each hop's state reference.
Established frames may carry a short local selector or none. Bootstrap and
fallback must convey enough context to establish or restore the agreement.
Unknown, revoked or stale state requires bounded recovery or rejection. Preserve
nonce uniqueness, integrity verification, anti-replay and required ordering
across compact framing and recovery. A native protocol borrowing QUIC semantics
without UDP/IP is QUIC-derived, not standards-conformant QUIC.

**Example:** Alice asks for delivery to the person she knows as Bob. She requires
content confidentiality, authenticated delivery, a deadline and sender anonymity
against specified observers. Evaluate IP, radio, SMS, USB or store-and-forward
against those requirements, including what the lookup itself reveals. Preserve
Bob's referent across admitted paths. Report acceptance, forwarding, delivery to
a device and acknowledgement by Bob separately. An available gateway that leaks
Alice's identity to a protected observer cannot serve as an automatic fallback.

## Structural efficiency and open design questions

Shape Math is a proposed evaluator for admissibility, dependencies, selection
and reevaluation. Its operators and performance require validation. The intended
construction invariant is `C_steady = f(active aperture, relevant dependencies)`.
This applies to established operations under controlled resource conditions;
measure discovery, negotiation, reservation and dependency upkeep separately.
A previously unrelated change that creates contention is a relevant dependency.

The [indexed admission fixture](../../../conformance/suites/core/test_aperture_cost.py)
compares 1 and 10,000 unrelated resources. Discovery visits grow from 3 to
10,002; maintaining two dependency edges and issuing 101 session lookups costs
the same number of indexed operations. Unrelated revocation invalidates zero
sessions and grant revocation invalidates one. These are model operation counts,
not timing or memory measurements of a deployed Fabric implementation.

Open: formal graph types and admissibility grammar; per-dimension composition
proofs and freshness rules; distributed agreement and revocation; continuity
under key rotation; reservation, fairness and conflicts; partial failure,
duplicate operations and uncertain completion; private discovery, logging and
observer correlation; switching costs and hysteresis; measurable bounds for
the construction invariant.

## SDK acceptance criteria (qualification pending)

| Exercise | Required observation |
|---|---|
| Two peers select a private representation | Agreed outcomes survive without a universal packet layout. |
| Grow an unrelated graph while replaying an established workload | Hold aperture, dependencies and resources fixed; compare behavior, graph visits and steady-state cost against a declared tolerance. |
| Translate a local name across frames | Preserve referential continuity; equal spellings without evidence do not suffice. |
| Change carriers for one message intent | Preserve its target and end-to-end operation identity. |
| Compare a local shared buffer with a copying path | With equal mandatory assurances select the shared path; verify the same backing storage and zero payload copies for the measured segment. |
| Require conversion or cross a host boundary | Account for every observed copy; mark hidden stages unknown. Refuse a mandatory zero-copy segment if unverified. |
| Revoke a shared channel while a reader holds a buffer | Deny new access, prevent premature reuse and retain accounting until confirmed reclamation. |
| Request an ungranted D-Bus member or buffer range | Refuse before invocation or disclosure, including through a fallback adapter. |
| Offer a route whose discovery step violates mandatory privacy | Reject before the forbidden disclosure occurs. |
| Delegate a narrowed grant, then revoke it after planning | Widened operations are denied; the revoked grant cannot authorize execution. |
| Lose or reuse compact forwarding state | Recover within bounds or reject without dispatching to another referent. |
| Interrupt execution by link loss, revocation or budget exhaustion | Report explicit disposition and known completion; never silently downgrade or blindly repeat an uncertain effect. |
| Compose individually protected hops through a shared observer | Keep the end-to-end claim unverified unless its own assumptions and evidence hold. |
| Inspect a reservation and renegotiation | Expose costs, assurance changes and authorization within the disclosure aperture. |

Related precedents: RINA (recursive networking and policy), SCHC and ROHC
(shared-context compression), DetNet and TSN (determinism and reservation),
IPsec traffic-flow confidentiality, Tor and mix networks, Bundle Protocol
(intermittent delivery), and capability systems (scoped authority).
