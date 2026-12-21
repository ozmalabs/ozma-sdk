# OzmaDelta services execution DAG

| Node | Needs | Qualification |
|---|---|---|
| A. Event schema | — | Verify detached signed ledger points and reject substitutions. |
| B. etcd lifecycle | — | Renew a real grant, fail over safe reads and reject stale owners. |
| C. Deployment watches | — | Stream bounded events from a disposable API server and recover an expired resource version. |
| D. Authorized subscriptions | A | Mutual TLS peer authorization, scope filtering and signed page continuity. |
| E. Operation DAG | B | Persist running states, prevent silent replay, compensate descendants first. |
| F. Observation service | C | Re-read targets, track deadlines and report unhealthy states without autonomous mutation. |
| G. Execution tools | — | Apply a saved OpenTofu plan and approved localhost Ansible playbook. |
| H. Recovery orchestration | E, G | Verify actual tool effects, then separately request compensation. |
| I. Ledger replication | A, D | Validate and atomically resume a remote ledger page. |
| J. Review and release | A–I | Fresh Luna reviews, regression fixes, local qualification and remote verification. |

OMP/tmux waves: A–C, then E/G/I, then independent provider, ledger and workflow review. Host integrations D/F/H and qualification use isolated services and temporary data only.

## Review outcomes

Three fresh Luna sessions reviewed transport, replication and workflow behavior. The host checked each finding and ran [the integration procedures](../examples/infrastructure/services.md).

- Restrict keepalive failover to connection refusal. Never retry a transaction on another gateway. Test mixed-scheme rejection, identity preservation and renewal with the first member stopped.
- Validate supplied bookmark identity. Treat watch events as prompts for fresh reads; on expiration restart from a new snapshot. An error callback can deliberately terminate the observer.
- Reject truncated requests and mismatched streams. Reject repeated points in later pages. Require parents in the same replica stream, even if another stream already supplied the underlying record. Signing keys must be explicitly trusted by the receiver.
- Preserve interrupted forward and compensation states. Check every dependent before reversing a prerequisite. A premature compensation call leaves an untouched workflow executable. Test recovery and explicitly approved retries.
- Keep the scope of the claims narrow: this implementation provides signed one-way pull replication, not distributed transactions or active-active conflict resolution. The workflow graph is durable on one host. Approval, lease policy and observation belong to each effect's authority.
