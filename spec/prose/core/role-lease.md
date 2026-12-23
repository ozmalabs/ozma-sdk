# Role leases and independent checks — candidate 1

`org.ozma.role-lease/1` extends [scoped access](scoped-access.md). A role lease
activates a role for an authenticated agent. The policy defines independence:
two roles in a conflict pair require disjoint authenticated identities, including
controller and lineage roots, throughout the protected work. Checking direction
may be asymmetric; exclusion operates in both directions. A participant cannot
release, change sessions, fork and return as its own checker.

## Local authority profile

`ozma_sdk.delta_role_lease.RoleLeases` requires shared, trusted SQLite storage,
an authoritative clock in Unix milliseconds and host callbacks. Never expose
the database or authority object to workers. A host must negotiate this exact
profile before admission. Unsupported or missing facts hold the operation.

* The host selects a stable `scope` before reading work. Preserve it through
  retries, rebases, credential rotation and recovery. All competing authorities
  share the same database. Use a portfolio scope for strict lifetime exclusion;
  a separate case scope is valid only for genuinely independent work. Do not
  use a session, revision or agent-selected identifier as the conflict scope.
* `authenticate()` supplies `agent`, `controller`, `session`, sorted nonempty
  `lineage` roots, and `expiresAt`. Use canonical opaque IDs in one namespace.
  Resolve aliases and delegation ancestry independently. Session IDs are public
  references, never bearer credentials. Unverified provenance must be withheld.
* `policy()` supplies `scope`, positive monotonic `epoch`, `control` and `graph`
  revision IDs, `roles` mapping stable role IDs to permitted operations,
  `conflicts` as role pairs, `maxTtl` and `expiresAt`. Preserve conflicts and
  stable role identities for continuing obligations. A role rename or weakening
  requires independently governed migration of history. `eligible(agent,role,epoch)`
  returns a current absolute deadline including binding and grant lifetimes.
  `stopped()` must return false before activation or use. `may_revoke` is a
  separate optional authority, denied by default.
* For example, `author: [edit]`, `reviewer: [check]` with the conflict pair
  `[reviewer, author]` makes editing and checking mutually exclusive. A purchase
  workflow can instead declare `proposer: [submit]` and `approver: [accept]`.
  The reference profile conservatively records participation at activation.
  Waiting, expiry, release or revocation never clears this history.

## Transitions and effects

`acquire` atomically records exclusion history, generation, current activation,
request result and an OzmaDelta transition. One holder per role and scope.
Validity is `[validFrom, expiresAt)`, capped by policy, session and eligibility.
`renew` increments revision only if both original and successor leases remain
valid at the final authority check. A refused transition retains the latest
validated clock and policy observations, including when the session expired.
`release` and `revoke` compare the exact current
activation. Takeover increments generation. A new policy epoch supersedes prior
leases. Reusing a request ID with the same authenticated input returns the
original result, even if now stale; changed input conflicts. A lost response
must be reconciled before repeating work. No operation dispatches automatically.

`fenced` checks current identity, operation, policy, generation, revision and
time under the takeover lock. Only run a short local callback. A projection
is evidence, never a credential. Task claims and [resource leases](resource-lease.md)
remain separate. A remote effect owner must transactionally enforce both role
and resource fences; a local callback cannot fence an external effect. This
candidate does not implement a distributed authority, external rollback
checkpoint, or independently witnessed outcome receipts. Protect and retain
the store; never initialize over lost history. Record denied access at the host.

## Account reservations

Use [account leases](account-lease.md) for host-managed reservations that can
outlive a login. Agent activation and its durable independence history still
apply when an agent acts for an account. Require both checks for such work.

## Design references

* [NIST RBAC](https://csrc.nist.gov/projects/role-based-access-control/faqs):
  assignment and activation are distinct; session-only exclusion ends too early.
* [Workflow satisfiability](https://arxiv.org/abs/1205.0852): retaining task
  participation constrains who can perform later steps.
* [etcd ownership checks](https://etcd.io/docs/v3.6/dev-guide/api_concurrency_reference_v3/):
  compare ownership at the destination transaction.
* [Macaroons](https://research.google/pubs/macaroons-cookies-with-contextual-caveats-for-decentralized-authorization-in-the-cloud/):
  attenuation can narrow invocations but cannot prove independent control.
