# Host resource lease integration handoff — RL1

SDK candidate: `org.ozma.resource-lease/1`; schema
[`resource-lease-v1.schema.json`](../spec/schemas/core/resource-lease-v1.schema.json),
[prose](../spec/prose/core/resource-lease.md), offline model
[`tools/resource_lease.py`](../tools/resource_lease.py), fixture
[`resource-lease-v1.json`](../conformance/golden/resource-lease-v1.json),
tests [`test_resource_lease.py`](../conformance/suites/core/test_resource_lease.py),
and Rust consumer example
[`resource_lease.rs`](../rust/ozma-interaction/examples/resource_lease.rs).
This remains draft, not an alternate resource authority.

## OzmaOS handoff

Target existing authority: `core/ozmad/src/model/resource_graph_lease.rs`,
`local_lease_coordinator.rs`, `mesh_local_admission.rs`, plus the sequencing
barrier `capability_lease_handoff.rs`.

- Keep `DurableResourceGraphLeaseModel` as the only capacity and host-lease
  authority. SDK request/snapshot is a portable boundary, never a second
  capacity ledger or journal.
- Construct caller/owner/task metadata only from authenticated local
  membership/session/workload context, not request fields. Revalidate anchored
  membership/revocation and current host epoch, task claim epoch, host lease
  epoch, fence token and expected revision at each effect boundary.
- Keep epochs distinct: B3 `taskClaim.claimEpoch`, host `leaseEpoch`, and OS
  `fencing_token`. Renewal is a new durable model CAS operation on the same
  exact active lease. It must not regrant changed claims using an old
  idempotency receipt. Current OS resource graph has no renewal API.
- Capacity comes from one stable observation ceiling; subtract system reserve
  once and serialize all four resource dimensions together in the durable
  coordinator. Checked arithmetic only. Failed dimension means no partial
  grant. A stale/unknown capacity observation is refusal.
- Preserve existing staged lifecycle: persist fence intent; ask backend to
  fence and drain; verify exact node and newer OS token plus no outstanding
  effects; then durable `confirm_fence` releases non-retained reservation.
  Expiry/process death/restart/lost replies do not release capacity.
- Report actual backend enforcement strength. A hard claim cannot be admitted
  against best-effort process-group enforcement. `NativeProcessLeaseBackend`
  already requires hard process-tree containment for its compute path.
- Add retained shared-memory accounting in the same authority. Reserve it once,
  keep it held across process exit, host restart, expiry and fence completion.
  Only a host-observed exact allocation reclamation receipt, bound to host
  epoch/lease/fence, can decrement it. Idempotent identical receipt only.
- Add OS tests for the five-client 20-GiB observation/6-GiB-per-claim OOM
  vector with system reserve; concurrency against one durable revision;
  stale epochs; retained allocation after process death/reopen; stale/incorrect
  drain acknowledgement; failed second-dimension rollback; and release only
  after drain/reclamation. Exercise actual selected enforcement backend; SDK
  fixture success is not host qualification.

## Ozagia B3 handoff

Target B3 in
[`../ozagia-bootstrap/docs/plans/2026-12-17_ozma_bootstrap.md`](../ozagia-bootstrap/docs/plans/2026-12-17_ozma_bootstrap.md).

- B3's deterministic local coordinator owns queue admission, task claims,
  claim epochs, effect fences, durable intent and receipts, subject to the B2
  journal authority. It does not own host capacity enforcement.
- Before any effect, obtain a host lease from the trusted OzmaOS authority for
  the full workload digest/vector/retained bytes, linked to but distinct from
  the active task claim receipt/epoch. Persist both receipts and epochs before
  dispatch. B3 queue preview or observed free capacity is not a grant.
- Renew only when both current task claim and host lease pass their own CAS
  epoch/revision checks. A renewed task claim does not extend host lease; a
  renewed host lease does not keep task ownership. Either stale/revoked means
  stop admitting effects and reconcile.
- On pause/cancel/revoke/expiry, stop new effects, record host fence intent,
  reconcile uncertain responses against host/workload journals, and await exact
  backend fence/drain before releasing resource capacity. Release task claim
  only under B2's own transfer receipt protocol. No blind retry after lost
  replies; exact same request ID/body is idempotent lookup only.
- B3 acceptance must separately test task-claim conflict and host capacity
  conflict, plus disjoint tasks, shared host exhaustion, lost reply, stale
  epochs, coordinator restart, second-resource rollback and independent
  verifier. This SDK reference does not implement B2 task journal semantics
  or prove B3 restart/transfer.

## Current qualification boundary

The executable fixture requests five 6-GiB claims against 20 GiB observed with
2 GiB system reserve; effective capacity is 18 GiB, so exactly three grants
fit and two refuse. Python model tests cover concurrent revision retries,
full-vector rollback, hard-enforcement threshold, active-renewal epoch checks,
expiry denial, retained memory after process death, exact fence/drain and
explicit idempotent reclamation. Rust example serializes one schema-shaped
`{request, expectedRevision}` request only.

Not qualified: SDK schema is draft; reference is in-memory, unauthenticated and
not host-kernel enforcement. OzmaOS has not added renewal/wire mapping,
retained-memory journal/accounting or the listed host runtime tests. Ozagia B3
has not integrated the host lease or B2 durable task journal. No two-consumer
schema/trace review, crash/restart or actual memory enforcement evidence exists.
Do not mark RL1/R3/B3 done based on SDK vectors.
