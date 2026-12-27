# OzmaPack distribution and update process (draft)

Scope: immutable releases of operating systems, applications and resources.
This proposal defines behavior. Wire encoding, signing profiles and host
qualification remain open. Existing packs confer no installation authority.

## Executable offline experiment

From the SDK root on Linux:

```sh
cargo build --locked --manifest-path rust/Cargo.toml -p ozmapack-update
uv run --script tools/test-core-update.py rust/target/debug/ozmapack-update
```

The Python TUF 7.0.1 fixture publisher creates ephemeral signing keys and
synthetic payloads. `tough` 0.24.1 reads the offline repository with a
separate trusted root, pre-created private state directory and trusted host
clock. Consistent snapshots are required. The first delegated role must be
`core`, terminating, with direct targets `core.json` and `block-<sha256>`.
The client rejects a top-level descriptor override and checks each fetched
target against the Core delegation. Tests exercise dual-signed root rotation,
retired keys, conflicting same-sequence descriptors and lock contention.
Multi-key thresholds, long rotation chains and offline time remain unqualified.

`core.json` is a TUF target. Its exact bytes are the Core generation artifact.
The experimental `org.ozma.core-pack/1` schema binds target, sequence,
rollback_index, generation and exactly two projections (`boot`, `core`).
Each binds byte length, SHA-256, header pin and ordered SHA-256 block targets
(64 KiB, short final block allowed). The boot selection requires `uki` and
the read-only image requires `init` in representation `native`.

Run the blocking CLI on a dedicated worker with host-owned paths:
`ozmapack-update REPO ROOT STATE NEW_DIR TARGET MIN_SEQUENCE [BASE]`.
Use a new directory on every attempt. An interrupted directory can serve as
BASE; only matching same-offset blocks are copied. Never infer admission
from file presence. Before fetching payloads the Linux worker checks available
space and preallocates both projection files. The host must budget additional
metadata and state space, supply protected policy, validate the independent Core signature and recheck immutable
bytes before selection.

Use one private local state directory per repository and original bootstrap
root. The worker takes an exclusive advisory lock there for the entire run.
The original root's exact bytes identify the enrollment. Refresh begins with
the persisted `root.json`; missing or unreadable enrolled roots stop the
update and require trusted repair. Preserve this directory across restarts.
After projection readback, persist the target's highest staged sequence and
exact descriptor digest. Record a prepared receipt in private state keyed by
canonical staging path, rename `pending.json` to `core.json`, sync the directory
and record publication. Keep the path stable and unique for each attempt.
Run `ozmapack-update recover STATE DIR` to reconcile a prepared or published
receipt. This rechecks descriptor identity, both projections and the current
staged offer without contacting a repository. It cannot refresh authority.
Before a prepared receipt exists, retry in a new directory with the interrupted
directory as BASE. Retire failed directories under host storage policy.
This record cannot prove activation or defend against restoration of the
state directory. Host transaction receipts and protected floors remain required.

## Repository and installation authority

Use [TUF 1.0.37 §§5–6](https://theupdateframework.github.io/specification/latest/)
as the proposed repository profile. Use an established client and publish
its exact version, encodings, limits and interoperability fixtures before
claiming compatibility. An independently signed channel list alone cannot
show that all targets came from one repository snapshot.

* Provision each repository root out of band. Keep root keys offline. Rotate
  one version at a time, requiring distinct-key thresholds under both old and
  new roots. Persist each verified root. Root threshold compromise requires
  trusted re-enrollment. Never take a replacement root from a mirror on trust.
* Delegate disjoint Core, recovery and application target paths. Resolve a
  channel through a delegated target in a consistent snapshot. Verify the
  descriptor again under host release policy. Neither a timestamp signer nor
  an application publisher may authorize Core. Keep repository trust separate
  from the platform's boot keys and the [firmware rules](protocol/08-ota.md).
* For managed deployments, borrow the image/Director separation from
  [Uptane 2.1](https://uptane.org/docs/2.1.0/standard/uptane-standard).
  Require a current fleet assignment binding device or cohort, descriptor
  digest, target and rollout window in addition to release authorization.
  Pause promotion on failed canaries under operator policy. A withdrawn
  assignment stops new trials; reconcile any trial already in progress.

Keep these values separate, following the manifest sequence and compatibility
rules in [RFC 9124 §§3.2, 4.3](https://www.rfc-editor.org/rfc/rfc9124):

| Value | Scope and rule |
| --- | --- |
| Repository versions | Persist verified metadata per repository and role using TUF's rotation and rollback rules. |
| Release sequence | Non-wrapping authorization order per publisher namespace, product and target, shared across channels. Compare with committed and outstanding staged offers; reject equal sequence with different descriptor bytes. |
| Package generation | Identifies content. A new release may intentionally reuse older resources if host policy and the floor permit. |
| Protected floor | Host-enforced minimum for execution. Core maps the descriptor's security epoch to the signed platform rollback index and checks the bound identity. |

Trial fallback selects the existing eligible committed installation. It never
resets repository state or admits a lower offer. Preserve failed descriptor
identities across reboot; retries require explicit host authorization.

## Publish and distribute

1. Freeze a closed [OzmaPack](ozmapack.md) generation. Produce immutable
   target projections and verify their resource bindings against that source.
   For a bootable release, include every boot dependency in the release set.
   Before export, list the exact [OZBOOT01](ozmaos-pack.md#ozboot01-projection)
   keys (including `uki` for Core) and check each native resource's logical
   size at that generation. Pass their approved cumulative ceiling as
   `max_logical_bytes` to the boot exporter. Allow for the header, directory and 4096-byte
   alignment. Sparse resources are written at full logical length.
   Separately, set [OZMARO01's `max_logical_bytes`](ozmapack-ro.md#bounding-logical-export-work)
   for the core image. It covers history, including retired revisions;
   `direct` controls placement and does not restrict the exported set.
2. Sign a release descriptor binding product, channel, target, hardware and
   reader requirements, package ID, generation, release sequence, security
   epoch and the complete artifact list. Each artifact binds role, format,
   exact length and SHA-256 of the distributed bytes. Include the trusted
   header digest for [OZMARO01](ozmapack-ro.md). Bind any required base,
   chunk table and dependencies by digest. Keep the descriptor detached
   from the bytes it hashes. Reject duplicate roles within a target.
3. Publish immutable objects by digest first, then descriptors and channel
   targets, delegated and top-level targets metadata, snapshot and finally
   timestamp. Retain intermediate roots and referenced objects for supported
   update paths. Export the same chain and complete target set for offline use.
   HTTPS mirrors, mesh caches and offline media carry identical metadata
   and objects. A transport cannot grant publisher authority.

## Consume

1. **Discover.** Start with host-provisioned trust roots, allowed release
   roles, channel, target and size limits. Record trusted update start time.
   Refresh root, timestamp, snapshot, targets and required delegations in
   order. Check expiry against that fixed time, versions, lengths, hashes and
   delegated scope. Bound metadata bytes, root steps and delegation visits.
   Without trustworthy time, or with expired final metadata, defer new offers
   even on offline media. Repository expiry alone cannot disable a previously
   committed boot. Repeat refresh before a deferred activation; require the
   same descriptor to remain authorized. Never silently retarget staging.
2. **Plan.** Verify descriptor length, digest, signature, scope, compatibility,
   dependencies and local security floor. Reject older release sequences and
   changed content at an accepted sequence. A retry of the same digest is
   idempotent. Reserve bounded staging space before downloading artifacts.
3. **Fetch.** Start with full objects. Resume only for the same descriptor
   and artifact digest. Recheck persisted ranges; count a chunk as verified
   only against a signed offset, length and digest. Optional reuse from a
   verified base must reconstruct the same target bytes. Fall back to full
   transfer if an optional base is absent. Reject an absent required base.
   Never patch the running generation.
4. **Stage.** Flush staged storage, read it back and verify every length,
   digest, format, generation binding and required resource. Reject missing,
   mixed or unsupported projections. Persist a verified receipt only after
   successful readback. Staging alone cannot change selection.
5. **Activate.** Ask the host to compare the expected active generation and
   staging identity with current state under exclusive update ownership.
   Recheck trust, revocation and floors. The host may deny, defer or start a
   bounded trial. Only the host can select a boot target or commit a release.
6. **Observe.** Query the host after restart or a lost reply. Record trial,
   commit, rollback or recovery from authoritative host evidence. Retain the
   previous generation until host policy explicitly releases it. A failed
   trial cannot silently restart on the next channel refresh.

## Transfer rules

Following [RAUC adaptive updates](https://rauc.readthedocs.io/en/latest/advanced.html),
use an authenticated target block index to locate reusable bytes. Verify each
source block before copying. Reject gaps, overlaps, zero lengths, overflow or
out-of-bounds extents in a complete index. Bound decoded sizes and retry
budgets. A cache hit never replaces complete staged readback.

For HTTP use single byte ranges over the exact identity representation
([RFC 9110 §§13.1.5, 14, 15.3.7](https://www.rfc-editor.org/rfc/rfc9110)).
Use a strong ETag with `If-Range` when available. Accept `206` only for the
requested offset, end, total and body length. Never append a `200`; restart
as a bounded full download. On `416` recheck local length and digest before
declaring completion, otherwise discard invalid progress and replan. A changed
validator invalidates unverified partial bytes. No ETag grants authenticity.

## Restart contract

Persist transaction ID, request digest, descriptor digest, expected active
identity, staging identity, verified progress, phase and host receipt. Bind
requests to the authorized caller and target. Reusing an ID with different
inputs is a conflict. Serialize selection per target. If activation outcome
is unknown, reconcile before retrying or freeing either generation. Cancel
before selection by discarding only transaction-owned staging. After selection
use host rollback policy. Report transfer failure, policy denial, stale base,
integrity failure, trial failure and recovery required distinctly.

## Required provider tests

Run each case against a clean client and again after restart. Record input
digests, trusted versions, selected generation, fallback, floor and receipt.

| Case | Required result |
| --- | --- |
| Offline, mirror, mesh and block reuse | Identical staged bytes and descriptor; source changes grant no rights. |
| Skipped root, repeated key below threshold, mixed snapshots, expired metadata | Stop before staging; retain valid root progress and committed boot. |
| Wrong hardware, application key for Core, mismatched assignment, revoked pending signer | Deny selection; invalidate pending authority. |
| Corrupt cache, truncated transfer, wrong `206`, `200` on resume, `416` | No unverified append or success; bounded recovery or transfer failure. |
| Insufficient space, changed active identity, concurrent activation | Preserve selection; report capacity or stale ownership. |
| Lost commit reply, power cut at every durable transition | Reconcile to one host outcome; no second trial or premature cleanup. |
