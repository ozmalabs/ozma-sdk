# OzmaDelta structured editing and workflow ownership

| Node | Depends on | Verification |
|---|---|---|
| A. Structured block identities | — | Stable paragraph/table/cell IDs and validated replacements. |
| B. Replicated journal | — | Compare workflow ownership and journal revision in one etcd transaction. |
| C. Browser draft | — | Reconnect without losing a draft or submitting implicitly. |
| D. DOCX proposals | A | Reconcile against the original export, reject unsupported changes. |
| E. SharePoint drive | D | Mock Graph transfers with conditional write and credential isolation. |
| F. Spreadsheet review | A | Rectangular edits, stale-cell detection and atomic decisions. |
| G. Workflow takeover | B | Reconnect through another member, reject stale ownership and require explicit recovery. |
| H. Presence transport | C | Authenticated long polling, no wakeup on identical presence. |
| I. Structured disclosure | A, F | Project approved cell facts without emitting document text or other cells. |
| J. Review and release | D–I | Three independent reviews, correction tests, local service fixtures, publication. |

OMP/tmux waves A–C, E/F/H and review use at most three Luna sessions. The host implements D/G/I and integration. Tests use disposable local services and mocked cloud responses. Physical host partitions and a real Microsoft 365 tenant require separate qualification.

## Review and qualification

Six implementation sessions and three independent reviews ran with `9router/cx/gpt-6-luna`. The Graph worker stopped before tests; the host completed the adapter and its fixtures. A fourth review session completed the interrupted Office review. Follow-up changes included simultaneous checks of both leases in journal transactions, recovery after failed compensation, persisted-state validation, draft storage warnings, stale-tab detection, and regression tests for snapshot isolation and conditional writes.

The Firefox exercise disconnects one editor, fails submission, reconnects, leaves and rejoins, restores the draft and verifies another user's acceptance. The etcd fixture uses different clients with one member down, replaces a target lease and verifies that the previous holder cannot update the journal. The Graph fixture passes a real DOCX package through a mocked download into paragraph review. See [structured review](../examples/coauthor/structured.md) and [replicated workflow recovery](../spec/prose/profiles/ozma-delta.md#replicated-workflow-recovery).
