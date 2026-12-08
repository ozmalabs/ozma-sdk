# Graph-only inference v1

This Ozma SDK contract describes a transport-independent request for an answer
derived from a supplied, scoped graph view. The [Python validator](../python/ozma_sdk/inference_contract.py)
uses only the standard library. The [request schema](../spec/contracts/inference/request.schema.json),
[result schema](../spec/contracts/inference/result.schema.json), and
[conformance vectors](../spec/contracts/inference/conformance-vectors.json)
are also included as package data under `ozma_sdk/contracts/inference/`.

## Request and authority

The v1 identifiers remain `ozagia.ozma.inference.request.v1`,
`ozagia.ozma.inference.result.v1`, and `ozagia.outcomes.graph_view.v1`. A request
carries an opaque `principal_ref`, `project_ref`, `intent_id`, and
`intent_revision`, along with a task, a scoped view, freshness bounds, and
limits. The only requested capability is `graph.read`; `max_model_calls` and
`max_cost_microusd` must both be zero. Fulfillment may use only the supplied
view and may not dispatch a model, spend money, invoke tools, or change
workflow state.

The envelope is untrusted data. Its principal, scope, capability, and digests
are not credentials or authorization. Before releasing a view or relying on a
result, the caller must authenticate the principal and check applicable grants,
scope, intent revision, snapshot freshness, deadline, and approvals against
its trusted local authority (the canonical outcomes journal in Ozagia).
A result is proposal text and citations; the caller retains workflow authority.
This contract does not specify transport, authentication, retention, or any
live fulfillment implementation.

## Time and correlation

Timestamps are nonnegative integer milliseconds since the Unix epoch. The
snapshot must be at or before creation and at most `max_age_ms` old at
creation. `deadline_ms` must be strictly later than `created_at_ms`. When the
caller supplies a trusted `now_ms` to `validate_request`, it must be at or after
the snapshot, within its maximum age (inclusive), and strictly before the
deadline. Validation without `now_ms` checks the request's internal time
relationships only.

`view.digest` is the lowercase SHA-256 hex digest of the canonical JSON bytes
of `view.payload`. The request digest is computed the same way over the entire
validated request. Canonical bytes follow Python's
`json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)`
encoded as strict UTF-8: sort object keys, preserve array order, omit
insignificant whitespace, and perform no Unicode normalization. Implementations
must match this representation, including Python JSON number formatting; this
is the original digest convention. The shared request vector remains pinned to
`0e8bcc75b7e57ee8b9bf2c6d1c2db3c508abe7e285c64ee55a0585d16fc8de72`.

The result repeats `request_id`, `request_digest`, and `view_digest`. All three
must match the exact request. When a caller has already seen a request ID in
its replay scope, an equal stored request digest means `replay`; a different
digest means `conflict`. The caller owns lookup, storage, and replay policy;
the digest comparison does not authorize returning an earlier result or relax
any current checks.

## Result and evidence

`fulfillment_mode` is `graph_only`. `complete` and `partial` carry a non-empty
answer; `partial` indicates the graph view did not support a full answer.
`denied` signals a policy refusal and `unavailable` signals inability to
fulfill; both carry `answer: null`. Usage must report zero model calls and zero
cost, with reported `elapsed_ms` between zero and `deadline_ms - created_at_ms`,
inclusive. The report is not proof of timely delivery or resource use.

Each `evidence_refs` entry must match, case-sensitively, a string `id` on an
immediate object member of the scoped `view.payload.nodes` or
`view.payload.relations` array. A relation endpoint, nested ID, or metadata
value does not establish membership on its own. Omitted or non-array
collections and entries without a string `id` supply no citation targets.
An empty citation list is valid. Membership shows the entry was present in the
supplied view; it does not prove the answer follows from it.

The original request allowed an open-shaped JSON payload object, and its
published example already cited a node's `id`. Keeping that shape means old
requests and their digests remain valid, even when they have no conventional
node or relation arrays. The earlier validator accepted any syntactically valid
citation. The SDK rejects out-of-view citations under the same wire version
because they violate the scoped-view guarantee; producers must omit any citation
they cannot bind to a node or relation actually included in the view.

## Byte bounds and validation

Each canonical request and result envelope is capped at 1,048,576 UTF-8 bytes.
The `task` is capped at 32,768 UTF-8 bytes. `principal_ref` and `project_ref` are
capped at 256 bytes, and `intent_id` and `intent_revision` at 160 bytes. An
answer is capped at the request's `max_output_bytes` (1–262,144 UTF-8 bytes),
measured on the text itself before JSON escaping. Bounded text fields must be
non-empty, encodable as strict UTF-8, and NUL-free. The request ID and up to 128
unique evidence references must be 1–160 ASCII characters, start with an
alphanumeric character, and otherwise use alphanumerics or `._:-`.

JSON Schema checks the structural envelope; its `maxLength` counts characters.
Use the semantic validator for byte limits, Unicode validity, timestamps,
digests, and evidence membership. `ContractError` signals a validation failure.
The SDK validates decoded objects and applies the envelope cap after canonical
serialization. A transport must bound its input bytes and reject ambiguous JSON
(such as duplicate object keys) before passing decoded data to the validator.

Numeric envelope fields use the JSON Schema integer model, bounded by
9007199254740991. The Python binding normalizes integral numeric spellings
(such as `1000.0`) to integers before computing the request digest.
