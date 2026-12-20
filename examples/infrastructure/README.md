# Observing real infrastructure changes

From the SDK checkout with Terraform 1.12.2 and `mkdir` on PATH, run:

```sh
PYTHONPATH=python python3 examples/infrastructure/run.py
```

This runs `init`, saves a plan and applies its exact bytes in a temporary local workspace. The built-in `terraform_data` resource uses a fixed local provisioner to create a directory. A filesystem observer checks it directly. The demo removes the directory externally and records a second observation. Expect `apply.converged` true and `later.converged` false. It recreates the directory, verifies restoration, then separately approves and applies a destroy plan linked to the original attempt. The configuration stays unchanged. No cloud provider or credentials are needed. Only run trusted plans: provisioners can execute code.

`ozma_sdk.ozma_delta.Infrastructure(path, scope)` is provider-independent. `plan(source, artifact, desired, observe)` returns a point for review. The host authorizes that point and supplies it to `apply(approved, artifact, actor=..., execute=..., observe=...)`. `execute` receives the saved bytes and returns the process exit code. `observe` reads actual resource state, returning one entry per desired address, including `None` for verified absence. Raise on unavailable observations. `inspect(observe)` records later drift. `history()` exports ChangeIR. Keep secrets out of addresses, labels and observations.

## Protection, monitoring and recovery

The plain API above delegates approval to the host. To enforce separate review, create a new scope with `policy=DeploymentPolicy(name, authorize, verify)` (see [run.py](run.py)). The scope persists its policy name. Without the matching provider, readers can export history but cannot write. `authorize(operation, actor, plan)` must return exactly `True` for `approve`, `apply` or `recover`. Call `approval = journal.approve(point, reviewer=identity)` and pass the resulting approval point to `apply` under a different identity. A superseding plan invalidates earlier approval. The host authenticates identities, protects the database, binds targets to artifacts and supplies trustworthy callbacks. The demo uses fixed test identities. `terraform_plan.summarize` retains resource addresses and actions, including destructive replacements, while excluding raw values. Addresses can themselves be sensitive. Summary checks alone cannot establish the behavior of provisioners.

`verify(plan, actual)` checks a continuing obligation whenever observation succeeds. `verified` is independent of equality (`converged`) and process `exit`. Treat unknown as unverified. Iterate `journal.monitor(observe, stop=threading.Event(), interval=60)` in a host-managed worker. The first check runs immediately on iteration. Each check records its observation; missing evidence is explicit. Set the event to stop. Another journal writer invalidates the monitor; restart it deliberately against the new deployment. Monitoring never repairs resources automatically. `journal.feed(after=point, limit=100)` returns the next records in order, excluding the supplied point. Omit the cursor for the first page. Save the last processed point to resume. The local reference scans the history for each page.

Use a trusted local POSIX directory. A persistent advisory lock file beside the database excludes simultaneous apply and recovery in the same scope on one host. Keep it in place. External controllers still require provider-native locking or conditional operations. A host crash or uncertain executor outcome blocks redeployment. Establish that the executor has stopped, then call `reconcile_interrupted(attempt, observe, actor=identity)` to record fresh observations and an unknown exit. Never blindly replay. A compensation request uses `plan(..., compensates=receipt['attempt'])` with the original observed baseline as the new target. It requires a fresh artifact, approval and observation. This cannot recover unobserved data or guarantee physical reversal.
## External observations and repair

Run `PYTHONPATH=python python3 examples/infrastructure/incident.py` with Python's optional `cryptography` package installed. A runbook decision requires a cache directory. The first observation records that it is missing; there is no prior deployment. A reviewer approves a plan and a separate lease holder creates the directory. A second observation records recovery. The example signs this record with an ephemeral Ed25519 key and verifies it, then deletes the temporary workspace. No cluster or credentials are used.

The [execution DAG](../../docs/ozmadelta-operations-dag.md) lists dependencies and review gates. The [example source](incident.py) demonstrates the full path. For a Kubernetes `apps/v1` Deployment fetched by an authorized host, use this read-only projection:

```python
from ozma_sdk.ozma_delta import deployment_status

facts = deployment_status(deployment_json)
point = ops.observe(facts, satisfied=facts['satisfied'])
print(ops.status(at=point))
```

Use a separate scope per cluster and target identity, including UID across recreation. Supply observations in source order. The adapter checks available replicas against the current generation's desired count. A lagging observed generation yields unknown. This covers availability only; it cannot establish rollout completion or application health. A host must fetch fresh data, authenticate its origin and record failures with `satisfied=None`. Arrival time is the trusted host clock, not the object's creation time.

`Operations` names each obligation and binds its grace and maximum evidence age in nanoseconds. A false observation opens a timer. At the inclusive deadline, fresh failure evidence permits a proposal. Stale or unknown evidence prevents repair without erasing an open timer. A true observation clears it. `status(at=point)` reconstructs the recorded facts and timer at a past observation; `status()` evaluates the latest sample at the current clock. No background action is scheduled by reading status.

`propose` creates a protected plan referring to the incident. `repair` checks the latest violation, approval and lease again before executing. The host supplies the executor and an independent baseline observer. Use a current resource version or equivalent conditional write at the provider. An approved plan does not freeze the outside world. Use distinct SQLite files for the lease authority, ledger and execution journal. Keep all writers on the same trusted local host with a consistent clock. Use `Leases.fenced` only for short local effects. External targets must enforce increasing fencing numbers themselves. SQLite leases are not distributed consensus, and a paused or isolated client might already have sent a remote request.

`Ledger.ingest` validates ChangeIR and atomically projects references, including ordered native parent IDs. `parents=` supplies cross-scope prerequisites at roots; `links=` adds existing points to selected native changes. Keep those links stable on replay. `feed(after=cursor,limit=100)` resumes after a committed point. `impact(point)` returns reachable descendants in append order. Edges are declared dependencies; they cannot establish physical causation. `ops.project()` catches up a deployment journal idempotently after an interruption. The journal and ledger commit separately: reconcile before retrying an external effect if projection fails. Keep original histories accessible for reconstruction. The ledger does not grant access control or retention on their behalf.

`delta_evidence.attest` signs a single ledger record including its parent list. `verify` uses the public key chosen by the verifier. It raises for invalid signatures. The host manages signer identity, key protection, authorization, retention and revocation. A valid signature authenticates the statement; it cannot establish that a sensor was accurate. Only store safe facts and references in this local ledger.
