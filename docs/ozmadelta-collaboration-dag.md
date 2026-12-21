# OzmaDelta collaboration and execution DAG

| Node | Needs | Acceptance gate |
|---|---|---|
| A. Resource identities | — | Stable across representations, checked against persisted document identity and rebased by revision. |
| B. Portable workflows | — | Strict recipe/schema, references and acyclic prerequisites. |
| C. Delivery worker | — | Persistent backoff and resumed cursor without persisted credentials. |
| D. Authority dispatch | B | One target lease per effect and immutable operation bindings. |
| E. Domain events | A | Durable document outbox and existing code/inventory ChangeIR ingestion into one ledger. |
| F. Offline edits | A, E | Independent edits rebase; stale overlap rejects the whole batch. Replay survives restart. |
| G. DOCX interoperability | A, F | WordprocessingML tracked text, comments and bold formatting with explicit subset checks. |
| H. Ownership and recovery | D | Independent worker contention, lease loss and explicit operator reconciliation. |
| I. Disclosure | C, E | Project permitted facts into a separate ledger and resume signed transfer after interruption. |
| J. Qualification | D–I | Independent Luna reviews, fault tests, SDK regression, staged diff and remote verification. |

Three OMP/tmux waves use at most three Luna workers each. Qualification is local and disposable. The tests simulate disconnection and concurrent workers; physical multi-host partition testing requires separate hosts.

## Integration and review

The host integrated the six implementation workstreams and completed the operation-ID dispatch binding after that worker stopped early. Three fresh read-only reviews covered document reconciliation, DOCX and execution/disclosure. Corrections included strict revision identities, balanced comment references, explicit unsupported state handling, aggregate package size limits, transactional projection and immutable disclosure replay. The workflow coordinator checks lease ownership around each callback. A provider must still enforce the fence when writing. The live test uses two clients of one three-member etcd cluster with one member stopped and one shared local run database.

See the [offline review guide](../examples/coauthor/offline.md) and [workflow profile](../spec/prose/profiles/ozma-delta.md#portable-workflow-bindings). For optional DOCX checks install `defusedxml` and `python-docx`. Run the existing [disposable provider fixture](../examples/infrastructure/providers.md#reproduce-the-integration-tests) for real lease takeover and compensation order. The disclosure test includes hidden intermediary nodes; delivery tests simulate a connection reset, reopen the replica and resume signed HTTPS delivery.
