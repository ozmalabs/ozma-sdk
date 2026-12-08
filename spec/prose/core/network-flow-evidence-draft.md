# Network IR flow evidence (experimental draft)

The [schema](../../schemas/core/network-flow-evidence-draft.schema.json) and
[golden vector](../../../conformance/golden/network-flow-evidence-draft.json)
project the common evidence and results of the Ozma N3 offline replay. The
schema applies to each `cases[].record`; the outer `cases` array and case IDs
belong to the test harness. The draft is for review and local conformance only.

## Normalize from the runtime fixtures

Runtime source: [Ozma integration commit `782bebecb`](https://github.com/ozmalabs/ozma/commit/782bebecb),
`controller/network_ir/fixtures/n3-flow-vector.json`, loaded by
`ReadOnlyNetworkInventory.from_fixture_directory`. Use the internal replay
snapshot and vector alongside the explain result; the public inventory response
does not include `max_age_seconds`, and the explain response does not echo the
selector or evaluation time.

1. Replay each provider independently. Linux uses `providers.linux.raw` with
   `import_rtnetlink` and scope `fixture:n3:linux`; bind `viewer`, `display`,
   and `management` to `linux:ifindex:2`, `linux:ifindex:3`, and
   `linux:ifindex:4`. RouterOS uses `providers.routeros.raw` with
   `RouterOSProvider.import_snapshot` and scope `fixture:n3:routeros`; bind
   the same segments to `routeros-interface:ether2`,
   `routeros-interface:ether3`, and `routeros-interface:ether4`. The runtime
   checks that the operation's two attachments resolve to distinct interfaces
   in the replay scope. Do not merge provider scopes or copy raw rows into the
   portable record.
2. Set `schema` to `org.ozma.network-flow-evidence/1`, copy the snapshot's
   `scope`, and project `inventory.status`, `inventory.observed_at`, and
   `inventory.max_age_seconds` from `snapshot.evidence`. For an installed
   synthetic vector, set `replay` to the vector's `version` (also the
   snapshot's synthetic replay `evidence.revision`). For inventory without a
   vector, set `replay` to `null`. Set `evaluated_at` to the exact `now` used
   by the evaluator. In synthetic cases `observed_at` marks the replay, not a
   device capture.
3. Evaluate `display-flow` and `management-isolation` in that same scope.
   For each result, copy `operation`, `status`, `finding` and `residuals`
   from the explain output, omitting its redundant `scope`. Set `selector`
   from `vector.selectors[operation]` when that supported selector is bound,
   otherwise `null`. Retain a known selector even when freshness alone
   prevents a verdict. Do not copy `expected` into the result, infer from raw
   inventory, or interpret a missing proof as a deny. Native interface IDs,
   raw policy data, and the authored policy/path itself stay at the source.

For the golden, pin the replay and evaluation clocks to
`2026-01-01T00:00:00Z`, keeping the adapter's 60-second freshness limit.
Use `Z` for the golden's UTC timestamps (equivalent to runtime `+00:00`).
Evaluate Linux `display-flow` again 61 seconds later for the stale case.
For the inventory-only case, use scope `fixture:routeros`, loaded from the
`success` case in `routeros-cases.json`, pin its import clock as above, and
evaluate `display-flow` with no bound vector. Fixtures and timestamps are
synthetic. The two provider results agree within those conditions: `rule:0`
permits IPv4 viewer-to-display UDP/443, and the `default` denies IPv4
viewer-to-management traffic. Neither covers reverse direction, bypass
paths, IPv6, or deployment behavior.

## Standalone conformance and gates

```sh
python3 -m unittest discover -s conformance/suites/core -p test_network_flow_evidence.py
```

The schema restricts fields and status/finding combinations. The semantic
test also checks replay provenance, freshness, scoped operation uniqueness and
residual linkage. It needs `jsonschema` and no runtime checkout or device
access. The record is a projection of an evaluated result; validating it
cannot recompute policy or authenticate an observation. `complete` refers
only to `synthetic-inference`. `partial` and `unknown` must carry an
`indeterminate` verdict and a residual, with no asserted enforcement point
or policy decision.

NetworkDeviceSpec remains gated: these vectors have no model, firmware/API
applicability, operational offload, or capability/deviation evidence to
validate such a contract. Stable extraction and publication remain gated on
named Linux and RouterOS flow qualification with scoped current enforcement
and independent forwarding evidence, plus reviewed Resource Graph bindings
and revision-scoped device applicability. The draft conveys no live provider
support or rollout status.
