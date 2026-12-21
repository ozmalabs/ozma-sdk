# OzmaDelta continuity DAG

| Node | Needs | Acceptance check |
|---|---|---|
| A. Block operations | — | Insert, move, delete, preserve cell IDs and refuse reuse |
| B. Journal and renewal | — | Persist audit entries separately and extend active grants |
| C. Browser vault and cache | — | Offline cold reload, unlock and reconnect |
| D. Structured events | A | Replay into a signed feed without document text |
| E. Word preservation | A | Keep style runs and embedded parts on narrow edits |
| F. XLSX | A | Typed projection and explicit formula dependencies |
| G. Graph changes | D, E | Durable delta pages and notification hints using mock responses |
| H. Target fencing | B | Real configuration writes conditioned on lease and version |
| I. Historical reports | D, F, H | Point-in-time counts across structured and execution events |
| J. Qualification | A–I | Independent review, recovery and service tests, publication |

Luna via OMP/tmux: first implement block primitives, renewal and XLSX, then Graph transport, Word editing and browser storage. Host integrates review, history, replicated execution and browser UI. Three fresh sessions review execution, document handling and client/synchronization paths. Use at most three concurrent sessions. Only disposable local services receive writes.

## Review and evidence

The three independent reviews covered workflow takeover, document integrity and client synchronization. Integration corrections included persisting compensation intent before target acquisition, checking observed configuration identity, refusing competing Graph cursor updates, preserving literal spreadsheet strings and restoring offline lookup from vault metadata. Tests verify missing historical points and stale versions fail closed.

The live fixture starts a child process which exits immediately after a real etcd configuration write. A second worker observes and reconciles the effect after lease expiry without replay. Another handler exceeds its original TTL. Firefox exercises offline reload, failed unlock, restoration and submission. Graph tests use simulated responses. A local quorum and process loss do not establish physical network partition behavior. See [workflow recovery](../spec/prose/profiles/ozma-delta.md#replicated-workflow-recovery) and [structured review](../examples/coauthor/structured.md).
