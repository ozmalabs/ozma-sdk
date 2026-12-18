# Independent review: `ozma-sdk:meta:G00`

## Dynamic registry follow-up · `a842038`

The graph, invariant ledger and lease schema are unchanged from `cddca585`.
The Python `tools/schema_registry.py` loader used by the graph and application
interaction tests now rejects duplicate members while reading the local registry
and indexed schemas. At `d2823c3` it silently accepted duplicate row members,
nested duplicates and escaped equivalents. All three were rejected at `a842038`.
An isolated registry pointing to the `ab90466` lease schema failed with
`duplicate JSON key: enforcement`. The corrected schema resolved by both
`org.ozma.resource-lease/1` and its `$id`.

From the SDK root in the conformance environment, run `PYTHONPATH=python python
-B -m pytest -q -p no:cacheprovider conformance/suites/core/test_sdk_graph.py
conformance/suites/core/test_application_interaction.py -k 'not native_gio_activation'`.
Result: 22 passed; native GIO activation excluded. The graph suite includes
the seven required-field mutations and observation/event direction checks.

G00's offline review is complete. Reject incompatible stored shapes until
their owner explicitly migrates them. No external store inventory, runtime
qualification or promotion is implied. For local rollback restore the reader
and its test together from `d2823c3` and withhold affected registry inputs;
that reader silently discards duplicate members. Keep the schema correction.

## Integration follow-up · `cddca585`

The coordinator separately inspected the seven ledger entries and their checks.
`application.task` pins operation identity, permissions and confirmation, but
cannot establish that the caller has permission. `interface.application` binds
the revision record and `interface.control` separates target, activation and
feedback; neither proves host behavior. `resource.lease` distinguishes epochs
and fencing, while `resource.observation` and `resource.event` distinguish the
embedded and standalone records. `instruction.acceptance` requires an array of
verifiers; the dispatch checker must still resolve the entries. A new mutation
test removes one required field from each record in isolation. This is a
structural check; the original independent assessment below covers the lease
correction specifically.

Draft 2020-12 comparison using the same observation/event examples as
`test_observation_and_event_are_not_interchangeable`:

| Source | Duplicate-key-rejecting reader | Embedded accepts | Standalone accepts |
|---|---|---|---|
| `ab90466` | rejected | event only with last-key-wins | event only with last-key-wins |
| `cddca585` | accepted | observation only | event only |

Literal schema filename searches found two SDK conformance suites, no direct
reader in the searched SDK Python/Rust, Ozma controller/capability, OzmaOS core
or Ozagia Python/Rust trees. Dynamic registry use and external stores remain
unassessed. Reject incompatible embedded events pending an explicit migration;
do not strip their lease IDs. No production pin or promotion follows from this.

**Review target:** `ozma-sdk-graph` `fc9417e261947d05cbcabe2c196345d0860f2a7d` (`dev/sdk-graph-20261218`). **Comparison:** `ab90466` to `fc9417e`. **Scope:** reviewed invariant `resource.lease`, schema duplicate-key protection and compatibility/impact of the corrected embedded enforcement schema. Read-only review; no work-item status changes.

## Finding

The exact one-line schema correction is appropriate: `ab90466` repeated the `$defs.enforcement` key, with the later definition describing a standalone event that requires `kind` and `leaseId`. JSON parsers that retain the last duplicate therefore made `lease.enforcement[]` accept the event shape and reject the intended embedded observation. `fc9417e` removes that duplicate, so the embedded array resolves to the observation object (`resource`, `strength`, `source`, `observedAtMs`, optional `detailDigest`); standalone `events[]` continues to use `$defs.enforcementEvent`, which adds required `kind: "enforcement"` and `leaseId`.

The checked-in structural test parses with `object_pairs_hook=graph.unique` and rejects duplicate keys. Its positive/negative Draft 2020-12 cases validate the intended observation at `/$defs/lease/properties/enforcement/items` and event at `/properties/events/items`, and reject their interchange. The invariant ledger separately pins the closed required field sets and bindings for `resource.observation` and `resource.event`. These are useful regression checks for the schema distinction, not a complete compatibility test of every consumer.

Within `spec/schemas/core/resource-lease-v1.schema.json`, the only source delta from `ab90466` to `fc9417e` is deletion of the duplicate `$defs.enforcement` line; this statement is limited to that lease schema file, not the complete repository revision range. Therefore no other lease-schema shape change in that file is attributable to this correction. A consumer using last-key-wins parsing at the older revision may have persisted the event-shaped representation inside a lease; those stored documents will fail the corrected observation schema. Do not silently rewrite them: inventory and explicitly migrate or reject them at the consumer boundary. Strict duplicate-rejecting readers fail closed on the old schema rather than selecting either meaning.

## Impact and limits

`tools/sdk_graph.py` validates duplicate JSON keys, the resource invariant's exact required fields, closed-object status, selected epoch/token references, and local schema bindings. `conformance/suites/core/test_sdk_graph.py` checks the embedded/event interchange counterexample. The ledger's `resource.lease`, `resource.observation`, and `resource.event` rules currently declare no semantic dependencies. The graph impact command can show indexed dependents but cannot establish runtime use or enumerate external consumers. `docs/sdk-graph.md` explicitly scopes this as structural graph evidence, not a full compatibility proof.

The joined OzmaOS checkout has a real consumer path: `core/ozmad/src/model/resource_graph_lease.rs` implements its own durable host lease and fencing state; `capability_dispatch.rs` records `ozma_resource_lease_id` and `ozma_resource_fencing_epoch`; and `capability_p2_cgroup_qemu.rs` checks the workload digest against the artifact before starting the workload. These are related concepts, not evidence that OzmaOS parses or accepts the SDK JSON schema's embedded enforcement array. Its Rust model has no such field. I found no joined Ozma consumer reader for `resource-lease-v1.schema.json`; the relevant consumer checkout is therefore not qualified for this schema correction by the graph test.

**Disposition:** accept the schema correction and its focused regression coverage as valid G00 work. Keep the invariant structural checks distinct from consumer qualification. Before promotion, require any actual SDK-lease-schema reader to demonstrate strict duplicate rejection and correct old/new embedded-versus-event handling; inventory stored lease documents if a last-key-wins reader existed. No claim of runtime compatibility, migration completion, or release approval is made here.
