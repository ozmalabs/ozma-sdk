# OzmaDelta concurrent editing and recovery DAG

| Node | Needs | Gate |
|---|---|---|
| A. Structural reconciliation | — | Concurrent disjoint edits survive; conflicting moves stop |
| B. Journal checkpoints | — | Atomic audit packing; recovery and continuation |
| C. Device identification | — | One-use challenges, revocation and scoped permissions |
| D. Structured browser client | A, C | Review cell and paragraph edits with two participants |
| E. Workbook import | A | Typed values and exact rectangular sums |
| F. Word media | A | Version-checked media replacement and unrelated part preservation |
| G. Graph subscription lifecycle | C, F | Mock registration, renewal, notification and removal |
| H. Provider execution | B | Conditional mutation, read-back and crash recovery |
| I. Historical views | D–H | Authorized point-in-time reports |
| J. Qualification | A–I | Fresh reviews, corrective tests, commit and push |

OMP/tmux Luna workers implement A/E/C and F/G/I in two waves. The host integrates the authorities and fixtures. Three independent review sessions follow. Tests use isolated services and mocked cloud responses.

## Review record

Six implementation sessions and three independent review sessions used `9router/cx/gpt-6-luna`, at most three at once. The merge worker stopped early and the workbook worker was interrupted after stalling. The host finished both modules. Review corrections covered atomic device challenge issuance and consumption, binding signatures to the exact browser request, verification within the blob transaction, and consistent replay of packed history. Structural review regression tests exercise persisted pending proposals after restart, independent insertion and a conflicting append.

## Recovery and provider boundaries

`checkpoint(worker, limit=32)` packs up to 48 consecutive audit events into one immutable etcd value under the workflow lease. It atomically compares the original revisions, stores the pack and advances the snapshot before the individual keys disappear. Lower the limit if the encoded pack exceeds 512 KiB. A reader pins an etcd revision and checks pack boundaries. Retry a read if that revision has been compacted. Upgrade all readers before packing. This reduces key count and preserves the full logical history; it does not provide archival deletion, disaster recovery from cluster loss or automatic etcd compaction.

`approved_apply` binds reviewed bytes and observation to an execution handler. Terraform still owns its backend lock. `deployment_scale` uses a Deployment UID, expected resource version, increasing fence and independent API read-back. `FencedBlob` compares the SQLite version and highest accepted fence under a write transaction, with one write per grant. These systems cannot atomically compare an external etcd grant with a native write. Retain provider preconditions and reconcile ambiguous effects. Only the co-located etcd configuration adapter performs both comparisons in the same etcd transaction.

The disposable control-plane fixture covers a three-process quorum with one member down, child-process death, replay through checkpoints, a real local Terraform create/drift/destroy sequence, and Kubernetes scale and compensation. A separate quorum-loss fixture suspends two etcd members, requires the remaining member to withhold confirmation, resumes both, revokes the previous grant and observes the outcome before a successor writes. A timeout alone cannot establish whether a write took effect. Kubernetes status is fixture-supplied. Physical host partitions and a live Microsoft tenant remain untested.

`report(ledger, through, scopes=allowed)` scans the inclusive ledger prefix and returns event and status counts plus transitive impact totals. A source contributes once per visible descendant; paths crossing omitted records are excluded. The cutoff must be visible. The host authorizes scopes and labels; status strings and scope names are exposed. Use the disclosure projection first when those labels are sensitive. The reference computes reachability in memory and can take quadratic time for long chains.
