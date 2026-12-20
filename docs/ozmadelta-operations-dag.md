# OzmaDelta operations DAG

Scope: a trusted Python reference host. No live cluster access or cloud changes. Each node has an acceptance test. Independent implementation nodes use at most three concurrent OMP Luna sessions. Integration depends on the published interfaces below; review runs against the assembled tree.

| Node | Depends on | Deliverable and gate |
|---|---|---|
| A | — | Shared causal ledger. Cross-scope links, replay, cursor resumption and impact traversal. |
| B | — | Exclusive leases. Race two contenders and reject expired fencing tokens. |
| C | — | Continuing obligations. Check grace, freshness, unknown evidence and recovery boundaries. |
| D | — | Signed evidence. Verify an event using an independently selected public key; reject altered evidence. |
| E | A, C | External observations and historical state. Ingest Kubernetes deployment status without a prior deployment. |
| F | A, B, C, E | Propose remediation only on observed violation. Require existing deployment approval, a fresh baseline and a current lease. Link execution evidence back to the observed incident. |
| G | D, F | Exercise end-to-end incident, repair, verification, impact query and signed evidence on disposable data. |
| H | G | Independent Luna reviews of primitives and integration. Resolve findings and run focused and combined conformance. |
| I | H | Inspect staged changes, commit, push and verify the remote revision. |

The journal is an audit record, not an authorization system. Scope fencing requires a cooperating target. External observations describe what the adapter can establish; they cannot establish why an object changed. Store safe state projections only. A trusted deployment service supplies authenticated principals, credentials and provider-native preconditions.

## Review record

Three Luna sessions implemented A–C. Two separate read-only Luna sessions reviewed the primitives and integration. Ledger review identified partial imports on a malformed late dependency and silent omission of descendants if storage order was damaged. Imports now commit as a unit and impact queries validate order and point identities. Regression tests inject an invalid final edge and reorder database rows. Integration review also covered stale or unknown evidence, cross-scope lease ownership, approval binding and invalid signatures. The final host-side review reserved `incident:` plan sources for the checked repair path, serialized observations against repair execution and tested ingestion beyond a single feed page.

Reproduce G with `PYTHONPATH=python python3 examples/infrastructure/incident.py`. The example requires `cryptography`. Run `PYTHONPATH=python python3 -m pytest -q conformance/suites/python/test_delta_{ledger,lease,obligations,operations}.py` in Bash for the focused suite. See the [operating boundaries](../examples/infrastructure/README.md#external-observations-and-repair) before connecting a provider.
