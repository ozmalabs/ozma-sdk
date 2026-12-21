# OzmaDelta provider execution DAG

| Node | Needs | Gate |
|---|---|---|
| A. Consensus-backed lease adapter | — | Atomic acquisition and conditional release via the etcd v3 API. |
| B. Deployment client | — | TLS reads and a UID, version and fence guarded Kubernetes patch. |
| C. Durable schedule | — | Atomic claims, bounded catch-up, stale completion rejected. |
| D. Disposable control plane | — | Isolated loopback processes, temporary test identities, teardown. |
| E. Deployment obligation | B, C | Fresh observations, stale generation handling and approved conditional scale-up. |
| F. Provider integration | A, D, E | Competing lease holders and real API operations, separating desired replicas from available replicas. |
| G. Review | A, B, C, E | Three fresh read-only Luna sessions; inspect and correct results. |
| H. Qualification | F, G | Targeted and combined conformance, docs, diff review, publish and verify. |

Run A–C concurrently through OMP/tmux with Luna. D is independent host work. No external credentials, workloads, existing clusters or shared deployment state are needed.

## Review outcomes

Three read-only Luna sessions reviewed etcd, Kubernetes and scheduling separately. Integration and review led to these corrections:

- Compare lease ownership and modification revision on release. Bind checks to the attached grant. Attempt grant cleanup on unsuccessful transactions. Test expiry, contention and stale release against a disposable quorum.
- Handle Deployments without annotations, test existing fences, check the lease immediately before patching and verify returned replica and fence fields. Reject duplicate proposals against an observation.
- Advance the schedule only on completion by the current claim holder. Reclaim an interrupted job at lease expiry even when the interval is longer. Test that a late callback cannot advance a newer claim.

The [provider guide](../examples/infrastructure/providers.md) records the test setup, authority boundaries and residual risks. Trust in live Kubernetes status requires a real controller and observation channel; this API fixture supplies status itself.
