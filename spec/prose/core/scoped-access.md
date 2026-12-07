# Scoped access records — draft 1

The [record schema](../../schemas/core/scoped-access-v1.schema.json) describes
JSON projections exchangeable under a service binding. Resolve all `mesh`
references in the established naming context. IDs and revision tokens are
opaque and compared exactly within scope. Seconds, role names and paths must
never be guessed from spelling. All times in this encoding are Unix milliseconds;
validity intervals are start-inclusive, end-exclusive. Reject inverted intervals.
Schema validity does not authenticate a record.

1. **Principal and binding.** Accept `principal` only from the trusted session
   authenticator for the current session. Keep the credential opaque and out of
   records and logs. A role binding names a versioned role definition, issuer,
   principal and resource scope. A caller's self-assertion confers no role.
   Check the authoritative current binding revision, status and validity at use;
   a stale active record cannot supersede revocation. A role definition may be
   provider-specific; an unknown role or unavailable authority cannot admit use.
2. **Decision and enforcement.** A control revision names its immutable rule,
   evaluator and authority. A decision identifies the exact policies, bindings,
   session, target and cutoff used. `expiresAt` limits reliance on that decision;
   it cannot extend a grant. An enforcer must also satisfy constraints and
   duties and recheck dependencies before releasing data. A decision ID refers
   to a single occurrence. A receipt links it to a distinct authenticated
   enforcement point and evidence source. `accepted` is not `observed`, and
   `duty-verified` needs evidence for that particular duty. An aperture evaluation
   receipt can support the decision; it is not evidence that a read occurred.
3. **Object reads.** `current:true` selects the current revision in the chosen
   view; bind the decision to the resolved pin before reading. A pinned request
   permits only that revision; if unavailable, never silently return newer bytes.
   For the fixture operation `object.read`, `observed`/`bytes-released` means the
   point observed release of the requested bytes, not remote persistence. Denial
   releases no bytes. Decisions and receipts have separate disclosure controls;
   a caller lacking inspection authority may receive only an opaque denial.
   Never reveal object existence, policy internals or metadata to explain it.

## Directory fidelity target (normative)

The reference target for users and permissions is lossless reconstruction of
Microsoft Entra identity and authorization configuration, including hybrid
deployments with Active Directory Domain Services (AD DS) forests. A scoped
access record is a decision-time projection. Many distinct directory states
produce the same effective grants; reconstruction therefore requires a source
graph in addition to those records.

* Preserve source system, tenant or forest scope, stable source identifiers,
  object types, typed attributes, extension values, and directed, attributed
  relationships. Preserve unknown values and distinguish absent, empty,
  unreadable and deleted data. Store direct membership separately from derived
  transitive membership. Keep guest objects, home identities and synchronized
  accounts distinct, with evidence for their links.
* Include users, groups and dynamic membership rules, applications and their
  tenant-specific service principals, app roles, delegated consent, scoped
  directory role assignments, eligibility versus activation, and conditional
  policies including exclusions and validity. Preserve provider-native rules
  when a local evaluator cannot interpret them; never convert them to grants.
* Model Entra cross-tenant settings separately from AD DS forest/domain
  containment and trust. A trust identifies the trusting and trusted sides,
  kind, direction, transitivity and restrictions (including selective
  authentication, SID filtering and name-suffix routing where applicable).
  Preserve source-native identifiers and flags. Neither containment nor trust
  alone grants a principal access to a resource. Two reciprocal trust edges
  cannot be assumed to have identical restrictions.
* Qualify round-trip fidelity against a versioned inventory and consistent
  source snapshot. Export from reconstructed IR alone, compare typed objects,
  edges, policies and extensions by source identity, and replay allowed and
  denied decisions under the same inputs. Test two distinct graphs with the
  same effective access (direct versus inherited membership) and a one-way
  forest trust with asymmetric access. Exact recovery must distinguish them.
  Record unavailable workloads, permissions, external dependencies and
  non-exportable state explicitly. An incomplete capture may support scoped
  decisions but cannot claim full-directory recovery. Restoring a new live
  tenant with provider-assigned identifiers or non-exportable credentials is
  a separate qualification from reconstructing the source model.

The offline [directory IR schema](../../schemas/core/directory-ir-v1.schema.json)
and [capture example](../../../examples/directory/capture.json) implement the
first fidelity slice. Each named source document carries an exact reversible
encoding and SHA-256 checksum. Node and edge observations point back to a row
or LDIF entry; the complete source row, not the edge alone, defines scope,
conditions, extensions and native flags. Duplicate observations across pages
are not distinct principals. Graph object IDs are tenant-scoped; LDIF DNs
are snapshot locators, not durable identities after moves. A trust partner
name is an attributed reference, not evidence of continuity with another
forest. AD direction flags are relative to the local domain. The adapter
does not flatten these into role grants. No Entra tenant is an AD forest.

From the SDK root:

```sh
python3 tools/directory_ir.py import examples/directory/capture.json capture.ir.json
python3 tools/directory_ir.py export capture.ir.json recovered.ldif --document trusts
cmp examples/directory/trusts.ldif recovered.ldif
```

The manifest enumerates authorized local exports, their
tenant/forest scope, collection and, for member pages and trusts, owning group
or local domain. A collector must supply each page separately and report missing
pages, attributes, policy dependencies and consistency limits in `gaps`. Empty
gaps do not certify completeness. The adapter preserves unsupported configuration
in source documents. `residuals` are recomputed from those documents and record
unprojected rows and unresolved external LDIF values. A supplied Graph page must
be a snapshot page; explicit delta markers and tombstones are rejected. The
collector must attest provenance when a response has no distinguishing marker.
Assigned and eligible role edges carry the original directory and/or application
scope selector. An evaluator must recognize and verify the selector against the
target in its tenant or withhold admission; absent scope cannot mean tenant-wide.
For LDIF, inline values are base64-wrapped bytes and external values are
`externalUrl` objects, never fetched. Trust direction is relative to the domain
containing the trust record: outbound means the local domain trusts the partner.
That describes an authentication path subject to restrictions; access requires
separate authorization. The adapter retains unsupported policy semantics
in source documents; it does not evaluate arbitrary native policy or provision
a tenant. Capture archives retain original values and need the same disclosure
and retention controls as their sources; checksums alone do not authenticate them.

## Runtime mapping (informative)

Inspected runtime revision `de5b3581ec1153f01202ba5499c4dd646fb386ba`.
Examples use synthetic identifiers and contain no credentials.

| Producer → consumer | Mapping and limits |
|---|---|
| `ozma-api/src/router.rs`: configured credential → `AuthenticatedPrincipal` → node handlers | Partial: `id: alice` and authenticated grants support the subject; mesh, issuer and session require trusted binding context. Grant strings do not establish membership of a named role. |
| `ozma-auth/src/grant.rs`: grant store → session admission | Partial: client ID, permissions, revoked flag and optional expiry are native. Convert epoch seconds explicitly. A named role binding and revision issuer require independent evidence; an unbounded grant may be projected with a shorter, explicit validity interval. |
| `ozma-aperture` evaluator → `ozma.v1.Receipt` | Partial: effective aperture, limiting frames, policy version and input hash describe evaluation. A scoped control revision, subject decision and effect receipt are new projections; without an observing enforcement point the effect remains unknown. |
| `controller/storage_index.py`: index providers → `StorageIndexManager.search` | Partial: a path hit identifies a view entry. It cannot alone supply a scoped object revision. Pinned reads and correlated byte-release evidence are new contract surfaces. |

The [conformance case](../../../conformance/suites/core/test_scoped_access.py)
models the decision and read boundary independently of runtime implementation.
No runtime endpoint, universal role catalog or particular credential format is
implied by this draft.
