# Experimental graph workload observation v1

`ozma.graph-workload/v1` is a shared, read-only observation envelope for graph
workload counts. It is not an application UI, graph source, scheduler, or proof
that the source was authorized. The caller must obtain expected identity,
visible graph IDs and supported capabilities independently from its trusted
observation context.

## Wire contract

The exact envelope is

```json
{"schema":"ozma.graph-workload/v1","source":"...","apertureId":"...","scope":"...","generation":0,"revision":0,"required":["workload-counts/v1"],"records":[{"id":"node-a","running":0,"queued":0,"attempts":0}]}
```

The canonical registered JSON Schema is `spec/schemas/core/graph-workload-v1.schema.json`.
The pre-registry candidate remains at `conformance/candidates/graph-workload-v1.schema.json`
as the wire-v1 reference. Registry identity is `org.ozma.graph-workload/1`; the
schema's explicit `x-ozma-wire-discriminator` bridge preserves the required wire
literal `ozma.graph-workload/v1` while keeping ordinary schema discriminators
strictly checked. The semantic validator additionally requires unique
record IDs, each ID in the separately supplied visible-ID set, exact equality
of `source`, `apertureId`, `scope`, `generation`, and `revision` to separately
supplied expected identity, and support for every capability in `required`.
Only `workload-counts/v1` is defined here. `records` is capped at 4096;
generation, revision and counts are nonnegative JavaScript-safe integers.
For every record, `running + queued <= attempts`.

No clamping, coercion, partial acceptance or fallback is allowed. Unknown
mandatory capabilities, stale/mismatched identity, hidden IDs, duplicate IDs,
unknown fields and malformed JSON reject the entire envelope. The IDs have a
restricted ASCII form `[A-Za-z][A-Za-z0-9_:-]{0,63}`. The source is
an identity label, not authentication evidence. Empty records are allowed.

## Validation and interop vectors

Python reference implementation: `python/ozma_sdk/graph_workload.py`.
Independent TypeScript SDK validator: `typescript/src/graph-workload.ts`.
From the repository root:

```sh
PYTHONPATH=python python3 -m unittest conformance.suites.python.test_graph_workload -v
```

The canonical positive vector is
`conformance/golden/graph-workload-v1-positive.json`; common negatives are in
`conformance/golden/graph-workload-v1-negative.json`. Test context is
`source=ozagia`, `apertureId=mesh-a/studio`, `scope=mesh-a`, generation 7,
revision 12, visible IDs `node-a` and `node-b`, and supported capability
`workload-counts/v1`. These paths are intended to be consumed unchanged by
the independent Studio TypeScript and Ozagia Python implementations.
Both implementations consume the shared negatives. Reference tests also cover duplicate JSON keys, bool-as-integer confusion,
identity drift and missing capability.

## Qualification boundary

This SDK fixture does not qualify production data acquisition, authentication,
grant enforcement, refresh/reconnect lifecycle, freshness policy, or any graph
presentation. A consumer must validate against trusted current context before
disclosure and reject stale input. There is no Studio production consumer yet;
the Python implementation is an SDK oracle, not evidence of Ozagia producer
interoperability. The envelope carries no timestamps and does not define an
ordering rule beyond the supplied generation and revision match.
