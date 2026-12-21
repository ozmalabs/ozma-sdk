# Kubernetes availability and etcd execution leases

Use `ReplicaFloor` to monitor one Kubernetes Deployment and propose a scale-up when both requested and available capacity fall short. It will also report a shortfall if only one count is below the floor. Where the requested count already meets the minimum, it refuses to add replicas: investigate scheduling, rollout and health instead. The adapter never scales down. A new UID needs a new scope. Include the cluster identity, UID and floor policy version in scope and obligation IDs.

## Reproduce the integration tests

On a disposable POSIX test host, put `etcd`, `kube-apiserver` and `openssl` on `PATH`. Tested with etcd 3.4.30 and kube-apiserver 1.30.14. These are fixture versions, not recommendations for cluster deployment. From the SDK root:

```sh
OZMA_TEST_CONTROL_PLANE=1 PYTHONPATH=python python3 -m unittest -v \
    conformance.suites.python.test_delta_etcd_live
```

The opt-in fixture generates temporary credentials and starts its own loopback servers on temporary ports. It never reads kubeconfig. Use a trusted, isolated machine: fixture etcd uses unauthenticated loopback HTTP. The first test races three clients on three members, stops one member, exercises conditional release through another and checks expiration and takeover. The second starts a separate etcd and a TLS API server with RBAC, creates a Deployment, and performs a conditional patch. The fixture writes the status subresource to simulate controller observations. No container image runs. All servers and data directories are temporary.

## Host integration

The following sketch assumes the trusted host provides separately configured TLS contexts, an existing protected `Infrastructure` journal, an `Operations` ledger, a target UID and authenticated principals. Grant access only to the intended Deployment and lease keyspace. No credentials are inferred from the environment.

```python
from ozma_sdk.ozma_delta import EtcdLeases, Kubernetes, Operations, ReplicaFloor, Schedule

leases = EtcdLeases(etcd_url, context=etcd_tls)
client = Kubernetes(api_url, context=kube_tls)
ops = Operations(ledger, leases, journal, obligation='api-minimum-3/1',
                 grace_ns=300_000_000_000, max_age_ns=90_000_000_000)
floor = ReplicaFloor(ops, client, 'production', 'api', uid, 3)
schedule = Schedule('observations.db')
schedule.register('api-minimum-3/1', 30_000_000_000)
# Invoke on each host scheduler tick. No repair is scheduled here.
outcomes = schedule.run_due({'api-minimum-3/1': floor.sample}, lease_ns=20_000_000_000)
```

`run_due` claims due tasks in SQLite, releases the database lock, then invokes trusted handlers. A result of `True` means the callback returned normally while still holding its claim. It says nothing about resource health. Read `ops.status()` separately. Failed calls return `False`; expired or interrupted work can be reclaimed. Normal completions skip missed intervals. Handlers must tolerate duplicate delivery and should fit within the claim lifetime. Run the loop in a host-managed service; the SDK starts no daemon.

For an observed violation, use `point = ops.status()['point']` and `proposal = floor.propose(point)`. A separate reviewer inspects the plan and calls `journal.approve(proposal, reviewer=reviewer)` to obtain `approval`. The executor then uses:

```python
lease = leases.acquire(journal.scope, operator, 30_000_000_000)
try:
    receipt = floor.apply(point, approval, actor=operator, lease=lease)
finally:
    leases.release(lease)
```

Every new observation supersedes the previous incident point. Coordinate sampling and review times; if the point, UID, version, target or evidence changes, start with a fresh observation and review. A repeated proposal for the same point is refused. The plan artifact binds the observed generation, resource version, replica counts and minimum. The JSON Patch tests UID and resource version and tests the prior fence when present. The adapter checks the lease immediately before the request and records its fence in `ozma.dev/fence`. The receipt reports desired replica count convergence. Sample again to establish availability after the controller observes the new generation. A stale generation yields unknown. Later observations link to the execution journal in the causal ledger.

## Boundaries

- The etcd v3 JSON gateway serializes acquisition with a create-if-absent transaction. Checks use a linearizable read. Release compares create revision, modification revision and owner/token value. TTLs round up to seconds and may be increased by etcd. The local expiry is a conservative estimate; keep clocks synchronized. This adapter supports bounded leases only. It does not implement streaming renewal. Reserve the key prefix and maintain monotonic revisions across restore. There is no automatic endpoint failover or ambiguous-write retry.
- An etcd transaction and a Kubernetes patch cannot commit atomically. Cooperating clients reject old fences once a higher fence is recorded. Restrict other writers with RBAC and admission policy; direct writers can otherwise change annotations or bypass these checks. Reconcile uncertain attempts before reissuing an effect. A lease alone does not make a local execution journal distributed.
- The journal, scheduler and ledger remain local. The integration tests cover process-level quorum on one host. They do not demonstrate network partitions, multi-host recovery, autoscaler coexistence or workload readiness. The adapter polls via GET; it does not consume a Kubernetes watch stream.
