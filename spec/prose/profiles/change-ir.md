# ChangeIR — OzmaDelta history representation, draft 1

[OzmaDelta](ozma-delta.md) coordinates changes across OzmaFS and OzmaDS. ChangeIR defines how to exchange the resulting retained histories.

Losslessness is optional and scoped. See [fidelity and lifecycle](ozma-delta.md#optional-fidelity-and-lifecycle). A mapping's structural and integrity requirements apply to an artifact claiming that mapping. They imply no promise that a provider preserves the source, its dependencies or the artifact indefinitely. A provider retaining only a summary must not present it as a complete native stream.

[Design research and proposed capabilities](../../../docs/change-ir-research.md) are non-normative. They describe possible extensions beyond this draft.

ChangeIR belongs to both [OzmaFS](ozmafs.md) and [OzmaDS](ozmads.md). It describes how resources and relationships in the [shared graph](storage-graph.md) evolve. Every domain can ask what changed, relative to which point, under whose authority, and what evidence connects it to another change. Each domain defines the meaning of its own transitions.

The current `org.ozma.change-ir/1` [schema](../../schemas/core/change-ir-draft-1.schema.json) covers retained, immutable history in one scope. See the [vector](../../../conformance/golden/change-ir-draft-1.json), [binding](../../../python/ozma_sdk/change_ir.py), [code graph](ozmads-code-graph.md) and [Git mapping](../../../python/ozma_sdk/change_ir_git.py). Existing [Git graph operations](../../contracts/git-graph-draft-1.json) retain their IDs and authority checks.

## Cross-domain interpretation (design direction)

Distinguish the identity of a thing, its state at a point, the transition that affected it, and evidence that someone observed the transition. Two different transitions can yield the same state. A grant can expire while the protected content stays fixed. A sensor can report a change without identifying who or what caused it.

| Domain | What can change | Evidence and limits |
|---|---|---|
| OzmaFS | Item revision, name, directory membership, mounted view | A rename and a content write have different subjects. An open pinned handle can keep reading its original revision. |
| OzmaDS | Records, schemas, query membership, stream frontier, computed result | Record input points and coverage. An unchanged result can have new dependencies. A gap prevents a complete transition claim. |
| Fabric and Control | Binding generation, route, grant, revocation | A past grant is evidence of a past decision. Reading its history or repeating its effect requires current authority. |
| Device and runtime | Desired configuration, applied generation, observed physical state | An accepted request, a device acknowledgement and a measurement are distinct evidence. Compensation may be possible where reversal is not. |
| Applications and agents | Intent, proposal, code, build, deployment, presentation | Distinguish proposed, validated, published, activated and rendered points. A passing test cannot establish deployment. |

**Example: changing a fan limit.** A settings editor proposes 70% in place of 60%. OzmaFS publishes configuration revision `r8`; OzmaDS reads that revision through a settings view. If the provider establishes that both describe the same write, link both views to one transition. The controller then accepts `r8`, the device reports an applied generation, and a sensor later measures RPM. Those are separate events in separate scopes. If the device is offline, the configuration can be committed while application remains pending. If telemetry has a gap, the time of physical effect may remain unknown. Restoring 60% is a new request; it cannot undo past physical operation.

Use explicit evidence for derivation or causation. A common timestamp, matching value or shared request label alone cannot establish either. Retain each provider's ordering and point semantics; use a vector when there is no shared atomic cut. A relation across scopes neither grants access to the other endpoint nor makes their writes atomic.

**History is a capability.** A provider may expose only current state, a leased observation window, a bounded journal, or reconstructible revisions. High-rate media and telemetry can identify ranges, epochs and discontinuities without creating a permanent node per sample. Two observations cannot establish every intermediate change. Changes in visibility, deletion, expiry and loss of observation must remain distinguishable where disclosure is allowed. The current complete-history mapping cannot encode a partial feed; use qualified observation until a compatible mapping exists.

## Common history

`scope` identifies the resource within an admitted issuer and generation. A local export supplies a label; it does not mint a global identity or grant access. `changes` is a DAG keyed by opaque native change ID within the scope and mapping. Each entry has ordered `parents` and an exact `result` point. Roots have no parents. Two changes may yield the same result. Preserve parent order and multiplicity. Reordering, flattening merges, substituting a current tip or guessing across missing history is forbidden. An empty history is valid for Git without reachable commits.

`native` retains the full mapping-specific representation. It must agree with the common graph. Unknown mappings, partial closures and unverifiable points fail closed in this draft. Producers must bound and authorize the complete export, including ref names, object bodies and all historical data. A partial or redacted export needs a separately qualified mapping. Do not treat a current checkout or a filesystem mount as a complete archive. Mutable proposals, observations, execution evidence, authorization and advancing a shared head remain separate operations.

### `code-graph/1`

Embed an `org.ozma.data.code-graph/1` document. Preserve authority and every retained revision. Map revision ID to the same result point, and the nullable parent to zero or one edge. A restore is a new change. The generic DAG supports merges even though this mapping currently provides a linear history.

### `storage-copies/1`

A **move request** declares an outcome. Its fulfillment can involve several independent changes. For one logical item and fixed revision, `copies` maps distinct copy IDs to known verified placements. `selected` is a logical pointer to one of them. Two copies may share a provider or tier. A pointer change neither copies nor removes data. The initial list describes the known scope only; it cannot establish the absence of other copies.

| Requested goal | Fulfillment condition |
|---|---|
| `select` | Switch the pointer from `source` to `target`. Keep the source. If the target already exists, only the pointer changes. |
| `replicate` | Verify a new target copy. Keep the pointer unchanged. |
| `relocate` | Select the verified target and confirm removal of the named source. Other copies remain independent. |
| `retire` | Confirm removal of an unselected copy while the named target remains selected. Useful for retrying cleanup. |

`requested` fixes the source, target ID and target placement including binding generation. A new target enters the known set only on `copy-verified`. Existing targets must match exactly. `pointer-switched` requires an existing target. `source-removed` requires a removal goal and the target already selected. Each step references its own evidence. Completion follows from the recorded steps. `failed` ends the request and preserves all prior effects. A timeout leaves the request pending. Never infer removal from successful cutover or infer physical erasure of all copies from a removal receipt.

Event IDs are unique and parent the next event. Results start at `copies:0` and advance to `copies:N` only for a change to the pointer or known set at one-based event N. Use fresh request IDs and never reuse a retired copy ID. This draft serializes requests per history, with one selected pointer. A provider must separately check admission, content identity, copy fidelity, holds, open handles and retention before acting. [Example: a hold prevents cleanup after cutover](../../../conformance/golden/storage-copies-draft-1.json).

### `storage-placement/1`

This older single-placement view records the effective binding only. Do not infer copy count, transfer mechanism or source disposal from it. Use `storage-copies/1` for fulfillment evidence.

Record changes to the effective storage binding, tier or access mode of **one fixed content revision**. See the [archive and recall vector](../../../conformance/golden/storage-placement-draft-1.json) and [Python binding](../../../python/ozma_sdk/change_ir_storage.py). `scope` identifies the logical item; `native.revision` stays constant. `initial` and each `target` identify a binding, binding generation, provider-defined tier and access mode. A cold tier may still be online. Access mode describes retrieval mechanics, independently of caller permission.

`events` is an ordered log with unique event IDs, evidence references and at most one pending request. `requested` names a fresh request and a distinct proposed placement. `confirmed` or `failed` must match its request and entire target. Failure leaves the last confirmed state in effect in this history. Use `failed` only for a definitive unsuccessful outcome; a timeout leaves the outcome unresolved. Each change names the preceding event as parent, or no parent for the first event. The result is `placement:0` initially and advances to `placement:N` only on confirmation at one-based event position N. Event and result identities are local to this history.

The provider must establish content continuity and supply authorized evidence. The mapping records assertions; it does not verify receipts, migrate bytes, delete replicas or guarantee a live read. Follow [Storage IR](storage-ir.md) for migration and admission. If a transformed copy changes the logical content, record a separate content revision. Multiple replicas, temporary recall leases and transfer progress require additional evidence outside this single-placement log.

### Physical deltas with external prerequisites

For the two mappings below, `changes` covers the complete changes **in this transfer**. An empty parent list on the first change does not imply an empty source. The required external base is explicitly identified in `native`. Never infer missing ancestry or treat a delta alone as a complete backup. Use canonical padded base64, lowercase hexadecimal digests, and one resource scope per document. The reference binding limits each binary input and reconstructed image to 64 MiB. See [usage and capture requirements](../../../examples/ozmafs/deltas.md).

#### `zfs-send-incremental/1`

Retain one complete OpenZFS incremental filesystem or volume send substream in `streamBase64`. `fromGuid` (required base) and `toGuid` (result) are nonzero, distinct, 16-digit hex snapshot GUIDs taken from BEGIN. `toNameBase64` preserves native target name bytes. Retain byte order, object set kind, 56-bit feature mask and 32-bit flags. The sole change ID is `sha256:` plus the stream digest; the result is `zfs:` plus `toGuid`. Multiple encodings can describe the same result. Check record and payload boundaries, target GUIDs, present record checksums and END checksum. Full sends, compound packages, resumed, deduplicated and redacted streams are outside this profile. An origin for a clone may be in another dataset. Compatibility and permission to receive require separate checks.

#### `sqlite-wal/1`

Retain one SQLite WAL epoch, version 3007000, in `walBase64`. `baseSha256` identifies the externally supplied original database bytes before this epoch, and `sha256` identifies the exact WAL bytes. Retain the page size, eight salt bytes in hex, frame count and last committed frame number. Require a valid header, complete frames, matching salts, rolling checksums and at least one commit. Each frame with nonzero post-commit database size terminates a transaction. It yields a change keyed by `sha256:` plus SHA-256 over the 32 raw base digest bytes followed by the WAL prefix through that frame, including the header. Result `wal:N` selects the one-based commit frame in this document. Parent is the previous commit in this epoch, if any. Preserve checksum-valid uncommitted tail frames but exclude them from published changes and recovery. Reject torn or recycled tails. A WAL does not authenticate its base. The capturing provider must establish the pairing and epoch boundary.

### `inventory-public/1`

The [inventory pilot](../../../examples/inventory/README.md) retains the public state of each published generation. `native.revisions` is a nonempty sequence of `{generation, state}` records beginning at zero with no gaps. Each generation's canonical decimal string identifies the change and result within this scope. Its parent is the preceding generation, if any. `devices` and `locations` are sorted by unique positive signed 64-bit IDs. Names are nonempty UTF-8 strings of at most 4096 bytes without NUL. Device names are unique by exact string comparison, each location reference resolves, and limits are integers from 0 to 100. Private calibration is excluded from every revision. This mapping preserves public states; it does not archive the private authority, individual editing actions or original Git history.

### `git-objects/1`

The lossless boundary is **the enumerated `refs/` namespace, HEAD and their complete native object closure** of a quiescent, trusted repository. Capture direct IDs and symbolic destinations separately. Encode ref names, tree names and bodies using canonical padded RFC 4648 base64. Preserve the repository object format. IDs use `sha1:` or `sha256:` plus lowercase native hex. Verify every ID against Git's exact `type SP decimal-length NUL body` framing. Parse object edges from those bytes, retaining order. A commit's result is its root tree; only commit parents appear in `changes`. Tree entries retain native mode and name bytes. Tags retain their native targets and annotations. Gitlinks reference external commits; never recursively import their repositories. Symlink target bytes remain blobs. The native bodies preserve original signatures, identities, timestamps, encodings, messages, whitespace and binary data. No signing, signature verification or implicit trust is performed.

The local example uses Git plumbing without replacement objects, text conversions, checkout or network fetching. It takes a ref inventory before and after traversal; this detects some concurrent changes but is **not** a repository lock. Use a frozen repository; only refs Git enumerates are covered. Shallow repositories and missing reachable objects are refused. Budgets: 100,000 objects, 100,000 refs and 64 MiB of uncompressed object bodies. This small reference implementation favors independent verification over speed. Restore targets a new bare repository, checks each native ID, runs `git fsck --full --strict`, and compares a fresh export before reporting success. The Python library and CLI are for trusted local input only.

Outside the boundary: unreachable or reflog-only objects, reflogs, worktree/index state, config, hooks, credentials, pack layout, hosting metadata, additional linked worktree HEADs, LFS payloads and submodule contents. A stash ref includes its reachable history only. Mapped `bind_code` links a specific commit, raw path, regular blob and code revision after byte comparison. Preserve the two resource scopes in any external provenance record. Equality does not establish continuity or propagate a write grant.

## Local exercise

From an SDK checkout, select a trusted, small repository and a new private output directory. A capture may include deleted historical content; protect it like the repository.

```sh
export PYTHONPATH="$PWD/python"
out=$(mktemp -d)
python3 -m ozma_sdk.change_ir_git capture "$repo" "$out/history.json" --scope demo:repo
python3 -m ozma_sdk.change_ir_git restore "$out/history.json" "$out/restored.git"
git -C "$out/restored.git" fsck --full --strict
```

For a read-only file view, see the [FUSE example](../../../examples/code-graph/README.md). Restoring a new bare repository is intentionally separate from advancing an existing Git ref. The latter requires the Git graph contract's independent authority, expected point and receipt semantics.
## infrastructure-apply/1

Each scope identifies one deployment target and a serial journal. `native.events` contains ordered records with `kind` and Unix `time_ns`. Point identities are SHA-256 of the compact sorted-key Python JSON encoding of `[scope, previous_point_or_null, event]` with ASCII escaping. Each point identifies a journal observation, not an immutable snapshot of live infrastructure.

- `plan`: a source reference, the saved artifact's SHA-256, and `before` and `desired` maps over the same resource addresses. Use safe opaque state references or selected observable values. Null at an address denotes confirmed absence. `policy` is a fixed policy name or null. `compensates` is null or a completed attempt point whose baseline equals the new desired state.
- `approved`: for protected scopes, a reviewer authorizes the exact plan point. The executor must be a different principal.
- `started`: the approved plan point and actor. Persist this before invoking the executor. A new plan supersedes an unstarted plan, but cannot supersede an outstanding attempt.
- `uncertain`: an executor raised or returned no valid exit code. Preserve whatever could be observed. The attempt remains open and blocks further plans.
- `finished`: the attempt point, exit code (null on manual reconciliation, with `recovered_by`) and observed map. A null map means unavailable evidence. A nonzero exit may accompany real effects. Even a successful exit requires verification.
- `observed`: a subsequent resource map for the last executed plan. Compare with the desired and previous observations to distinguish convergence, divergence and later drift. An observation does not prove causation.

For `uncertain`, `finished` and `observed`, `verified` is the independent policy result or null when unavailable or unconfigured. Verification may cover a different property from equality of desired and observed values. See the [Terraform apply demonstration](../../../examples/infrastructure/README.md). The journal omits the saved plan and raw provider state. It does not promise replay or reversal.
