# C1 dispatch identity evidence

## Scope and base

This checkpoint covers the offline `service_dispatch.verify` reference and
`conformance/suites/core/test_service_dispatch.py` lease-scope checks for
principal and session sharing. The C1 task describes complete
qualified identity comparison, rejection of bare local IDs, preservation of
`hostMesh`, and the remaining live lease lifecycle gap.

Base revision: `ba895e1e317b3912fe70817eeb1150e46179a453`.

## Cases

- Positive, for both `principal` and `session`: two warm leases use the same
  local ID (`alice` or `session-a`) in different meshes (`home` and `away`).
  The offline verifier accepts both leases.
- Negative controls: same qualified scope claimed by separate warm leases is
  rejected; a bare local ID is rejected; and a scope outside the matching
  mesh/domain is rejected.
- Existing admitted sharing cases continue to verify full qualified scope.
- A host-native holder without admission evidence requires a matching
  `hostMesh`; missing and different host meshes are rejected.

## Command and result

```sh
flock /applications/data/projects/ozmadev/.worker-recovery/heavy.lock \
  env PYTHONPATH=python \
  /applications/data/projects/ozmadev/.sdk-delivery-build/conformance-ci/bin/python \
  -B -m pytest -q -p no:cacheprovider conformance/suites/core/test_service_dispatch.py
```

Result: **12 passed**.

## Evidence limit

These are offline reference-model checks. Live host lease renewal, release,
expiry, fencing, and enforcement evidence remains external and is not claimed
by this result.
