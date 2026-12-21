# OzmaDelta operational services

## Multi-provider workflow

From the SDK root with `tofu` and `ansible-playbook` on PATH, run `PYTHONPATH=python python3 examples/infrastructure/workflow.py`. The [fixture](workflow.py) uses a temporary directory. OpenTofu creates `cache`, Ansible creates a marker inside it, and separately approved compensations remove the marker and then the directory. The fixture supplies its own reviewer and operator identities and checks actual effects. It uses the built-in `terraform_data` resource and localhost Ansible inventory.

Only run trusted artifacts in a trusted working directory with an isolated environment. The executors inherit the host environment, tool configuration and plugin search paths. A saved plan or a playbook can execute arbitrary code; localhost inventory does not constrain delegation or network access. Production approval must cover the toolchain, dependencies, environment and authority as well as artifact bytes. Timeouts can leave descendants or external effects running. Establish their state before reconciliation.

```python
from ozma_sdk.ozma_delta import Workflow

workflow = Workflow('runs.db', 'deployment-482', {'directory': [], 'marker': ['directory']})
state = workflow.run({'directory': provision, 'marker': configure})
# Only after separately authorizing compensation:
state = workflow.compensate({'directory': destroy, 'marker': remove_marker})
```

The POSIX coordinator serializes each run on one host. Handlers are supplied by the trusted host. The run ID freezes dependencies, not handler code or authorization. Use protected infrastructure plans and leases for the individual effects. `True` means verified success, `False` means known failure with no residual effect that needs undo. Raise for partial or uncertain effects. A crash or exception leaves `running` or `compensating` durable. Check the external target and establish the worker has stopped before `reconcile(name, success)`. Reconciliation does not itself execute anything. Run again to continue pending work. After compensation starts, forward execution is closed. A failed reversal blocks prerequisite removal. Use `retry_compensation(name, handler)` only after independent review and renewed authorization; then continue `compensate`. The fixture keeps approval handles in memory, so it demonstrates ordered effects, not provider credential recovery.

## Renewal and failover

`EtcdLeases([primary, secondary], context=tls)` accepts ordered endpoints of one scheme and cluster. The primary handles grants, acquire transactions and release. Do not automatically retry ambiguous writes. Linearizable reads can use a subsequent endpoint on transport failure. `lease = leases.renew(lease, minimum_remaining_ns)` reads a single keepalive frame and rechecks the same grant, owner and fence. The second argument is a minimum remaining lifetime, not a change to the server TTL. Allow enough margin for network delay. A connection refusal can fail over before a keepalive is sent. A timeout or invalid reply may mean that renewal happened; stop acting until ownership is established. The SDK does not start an automatic renewal thread. All writers need provider-native fences.

## Deployment observer

With the [replica floor](providers.md) configured, `Observer(floor, notify, timeout_seconds=10).run(stop, on_error=report)` runs until a threading event is set. `notify(state)` receives transitions, including deadline changes discovered by periodic fresh reads. `report(exception)` can raise to stop the host loop. A name-filtered watch starts at the version from a fresh read. Events prompt new reads; bookmarks carry no authority. HTTP or streamed 410 triggers a fresh read; reconnects also start from fresh state. This loop observes the latest state, not a lossless stream of every transition. The observer never applies repairs. Coordinate sampling with human review because new samples supersede prior incident points.

## Signed pull replication

`Subscription(ledger, stream, scopes, signer=key_id, private_key=key)` serves one fixed scope set per endpoint. Use a new stream identity for a new policy. Each event carries a signed ledger record. The signed page binds the stream name, signer, requested cursor and ordered event list. A permitted record referencing an excluded prerequisite stops delivery rather than revealing that parent. Scope grants cannot redact sensitive material embedded inside authorized references.

```python
from ozma_sdk.ozma_delta import Replica, Subscription, pull, serve

subscription = Subscription(source, 'public-v1', ['inventory'], signer='host-1', private_key=key)
# On the source host, serve in a managed process:
with serve(('127.0.0.1', 9444), subscription, context=server_tls, clients=[client_fingerprint]) as http:
    http.serve_forever()

# On the receiving host, using an independently pinned Ed25519 verification key:
replica = Replica('replica.db', 'public-v1', {'host-1': public_key})
count = pull(replica, ('127.0.0.1', 9444), context=client_tls,
             stream='public-v1', signer='host-1', public_key=public_key)
```

Use a server TLS context requiring client certificates and a client context verifying hostname and CA. Load distinct local certificate chains. The grant is the lowercase SHA-256 hex fingerprint of the DER client certificate. Signing requires the optional `cryptography` package. Resume with the same SQLite file. Event insertion, per-stream prerequisites and cursor advancement commit together. Exact redelivery is idempotent. Pull until `count == 0` for a catch-up pass. The page limit is 250 events and 4 MiB; reduce the requested count for large references. The server scans history for each page. This is a trusted reference host, with no quota service, revocation automation, multi-master reconciliation or guarantee against an authorized source withholding events. Signatures authenticate the statements, not the accuracy of the observations.

See the [execution DAG](../../docs/ozmadelta-service-dag.md) and [mutual TLS test](../../conformance/suites/python/test_delta_subscription.py).
