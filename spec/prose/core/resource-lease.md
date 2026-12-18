# Host resource lease — draft 1

`org.ozma.resource-lease/1` is a portable request and report boundary around
an existing host-local resource authority. It does **not** issue admission,
create a task claim, prove enforcement, or authorize a workload. The node's
single durable lease coordinator remains authoritative for capacity,
reservation, fencing and confirmed reclamation. Callers MUST send claims to
that authority; a locally computed projection or this document alone cannot
reserve resources. See OzmaOS `model/resource_graph_lease.rs`,
`local_lease_coordinator.rs`, `mesh_local_admission.rs` and
`capability_lease_handoff.rs` for the local implementation integration point.

## Claim vs host lease

A B3 task claim is the coordinator's scoped right to work on a task, identified
by source, task ID and claim epoch (plus its claim receipt when available). A
host resource lease is a separate host-issued reservation for one owner and
workload digest, with a host epoch, lease epoch, fencing token, bounded expiry,
resource vector and per-resource enforcement report. A task claim never
proves host capacity or enforcement. A host lease never grants task ownership.
Both identifiers and epochs MUST be retained when linked, and one MUST NOT be
used as the other's fencing token. Missing, stale or revoked task claim means
no new request/renewal; an already granted host lease still requires host
fencing and drain before capacity reclamation.

## Bounded request and atomic accounting

A request has an opaque idempotency ID, the expected host epoch and coordinator
revision, authenticated `{mesh,id}` owner, task-claim reference, workload
SHA-256, requested CPU millis, memory bytes, process count and storage bytes,
explicit retained shared-memory bytes, TTL and minimum enforcement. IDs are at
most 128 ASCII bytes; at most 4096 leases, pending requests and retained
allocations; at most four resource dimensions; maximum TTL is 300,000 ms;
every amount is an integer in `[0, 2^50]`. Equal request ID plus equal body
replays the original durable result. Same ID plus changed body is a conflict.
Overflow, absent/stale capacity, wrong host epoch/revision, insufficient
budget, exhausted history, or enforcement below the requested floor refuses
without a partial grant.

For every dimension, admission uses checked arithmetic and reserves the whole
vector in one host-coordinator transaction before effects:

Reserve contribution is not inferred from denial counts. The offline burst
comparison holds request count (5), per-client demand (6 GiB), observation
(20 GiB), client order, expiry and task mix constant; it changes only reserve
(2 GiB versus 0). Both yield three grants and two deferred synthetic jobs
because four 6-GiB claims require 24 GiB. The measured displacement is two
items / 12 GiB of deferred demand in each policy; receiver impact and recovery
benefit remain unknown. This counterexample says only that the reserve does
not alter this burst's admitted count. It does not show that the reserve never
protects another recovery obligation.

A release report and an allocation-reclamation report are separate evidence.
After release, non-retained lease amounts may stop counting as held, but the
retained segment stays charged. Even a confirmed partial reclamation does not
increase the observed-capacity ceiling. Install a fresh host capacity
observation after reclamation; the observation delta, baseline and timing are
the evidence of actual returned headroom. The fixture deliberately identifies
recovery bytes and post-release retained bytes separately and labels them
synthetic, not host measurements.

`effective_budget = observed_available - system_reserve`

`held = sum(all leases not confirmed released) + retained shared allocations`

`grant iff requested <= effective_budget - held`.

The observation's available capacity MUST be documented as one stable ceiling
for the lease epoch, not a newly sampled free value per claimant. The host
coordinator serializes concurrent claims against that same durable state and
expected revision. It MUST NOT sum independently refreshed free-space reports,
subtract an allocation twice, wrap arithmetic, or allow individual resources
to commit before the full vector. The five-client regression uses one host
with 20 GiB observed free and a system reserve of 2 GiB; five requests each
claim 6 GiB. At most three fit in effective capacity (18 GiB), and the other
two are refused. If the scenario instead defines 20 GiB as the usable budget
*after* system reserve, only three still fit; no interpretation grants four.

Shared memory that outlives a process is a retained allocation, not free
capacity. A process exit or lease TTL does not reclaim it. Charge it once to the
same host accounting pool until a host-side report confirms its exact allocation
was reclaimed. If the owner/process disappears or the host epoch changes, keep
the charge in a recovery hold; uncertainty is not a reclamation receipt.

## Lifecycle and reports

Apply the [core contribution test](reference.md#well-formedness-across-profiles)
to reserve policy. Compare incoming demand before admission, deferred or
denied work, outstanding commitments and observed service at the receiver.
Zero OOMs alone cannot establish either a useful reserve or wasted capacity.
Replay the same burst with a smaller reserve and a feasible substitute such as
checkpointing in isolation. Check recovery deadline, displaced work and actual
reclamation after release. A hypothetical saving is never usable headroom.

- `active`: host authority granted the full vector; start effects are still
  subject to the normal host workload coordinator and authority checks.
- Renewal is a compare-and-swap against host epoch, lease epoch, fencing token,
  owner, current task claim epoch and coordinator revision. It advances the
  lease epoch and expiry only if the host authority still validates the active
  lease, fresh capacity observation and claim. It never changes claim identity
  or resource vector. A stale caller cannot resurrect an expired/fenced lease.
- Expiry denies further operations immediately but does not free capacity.
  The host authority durably enters fencing with a strictly newer OS fencing
  token. The backend MUST enforce that token and report the exact node/token
  with all outstanding effects drained before release.
- `released` is accepted only for the exact lease/host/epoch and a strictly
  newer fencing token with `effectsDrained=true`. The coordinator, not the
  caller, accounts that acknowledgement and only then makes non-retained
  resources available.
- Retained memory requires a distinct exact allocation reclamation report
  bound to host epoch, source lease and current fencing token. Process death
  alone is insufficient. Confirmed reclamation decrements retained charge once;
  duplicate identical reports are idempotent, changed or stale reports reject.
- Enforcement reports identify resource, `hard`/`best_effort`/`observe_only`/
  `unsupported`, source and observation time. Admission refuses a minimum
  stronger than the actual host backend capability. A reported level is
  evidence from that backend, not proof that an arbitrary kernel enforced it.
- A coordinator/host epoch change invalidates requests and authorizations bound
  to an earlier epoch. Persisted active reservations enter recovery hold until
  the host authority revalidates their exact lease and fencing state. Never
  clear capacity on process restart, stale epoch, missing report or lost reply.

The offline verifier exercises policy transitions but has no signer, trusted
clock, durable journal, host identity, kernel/backend or concurrency authority.
Passing its vectors is not runtime qualification.

## Enforcement observation and event identity

An observation in `leases[].enforcement[]` inherits its lease identity from
the containing lease. Its position already identifies it as an enforcement
observation. The closed observation record omits `leaseId` and `kind` so a
second identity or discriminator cannot contradict that context.

An enforcement event in `events[]` has no containing lease. It carries
`kind: enforcement` to select the event shape and `leaseId` to identify the
lease it describes. Preserve both when recording an event. Neither shape
by itself acknowledges release or establishes that memory was reclaimed.
