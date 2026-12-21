# OzmaDelta meta-change and service integration DAG

| Node | Requires | Qualification |
|---|---|---|
| A. Typed revisions and cell anchors | — | Atomic formula and value decisions |
| B. Persistent browser device | — | Rejoin and retire an enrolled key |
| C. Journal backup | — | Verified restore to a separate empty authority |
| D. Native source publication | — | Replay committed OzmaFS generations and OzmaDS code histories |
| E. Meta-change authority | D | Nested immutable membership, fresh review on revision, evidence per leaf |
| F. Office synchronization | A | Idempotent import, explicit conflicts |
| G. Provider observations | C | Observe drift and recovery across restart |
| H. Independent analytical index | D, E, G | Authorized historical SQL counts without payloads |
| I. Integration | A–H | Signed review history, browser and disposable service checks |
| J. Release | I | Independent Luna review, corrections, conformance and push |

OMP sessions use Luna through tmux in waves of at most three. Host integrates the authorities and implements native publication, restore and meta-change semantics. No tenant or external infrastructure writes.

## Qualification and recovery

Six implementation sessions and three independent reviewers ran with `9router/cx/gpt-6-luna`. Corrections included a causal prerequisite for every application receipt, transitive permission checks, consistent analytics refresh across hidden rows, replay validation of workflow transitions, and serialized Office consumption. The [meta-change profile](../spec/prose/profiles/ozma-delta.md#meta-changes-pull-requests-merge-requests-and-rollups) defines direct membership versus causal edges. Run `PYTHONPATH=python python3 examples/coauthor/meta_change.py` for a two-request rollup with one shared member.

`delta_native.publish_snapshots` reads retained, projected `SnapshotStore` generations and emits digests. `publish_code` ingests validated code graph history. Keep root prerequisites identical across replay. `Index(path, scopes).refresh(ledger)` independently materializes only visible point identities, scopes, kinds and string status labels. `counts(point)` uses inclusive SQL aggregation. The index verifies the visible prefix on each full scan. Host policy must approve labels and scopes. `ProviderObserver(path, scope)` stores private flat values locally and projects status changes without those values. Use bounded read callbacks and supervise the polling loop.

`archive_workflow(worker)` captures a recipe, state and full audit in at most 512 KiB. Store the SHA-256 digest separately in trusted storage. Retire the old authority and stop workers before calling `restore(replacement, data, trusted_digest)` against an empty destination. The reference limits restore to 99 packs of 48 events in one etcd transaction. It restores workflow records only. Independently establish provider state and fence continuity before permitting execution: a fresh cluster can reuse revision numbers, and a backup cannot include effects after its cutoff. Interrupted nodes still require explicit reconciliation. No automatic retention deletion or cross-cluster failover is attempted.

Live fixtures terminate the source etcd process and restore a checkpointed interrupted workflow to a separate data directory, then verify that replay is blocked. Kubernetes observations follow API-level scale and compensation. Firefox verifies key persistence across reload with separate profiles. Office synchronization tests use a mocked drive feed with actual DOCX bytes and an interrupted receipt write. Real Microsoft 365, identity federation, physical partitions and pod scheduling remain outside these fixtures.
