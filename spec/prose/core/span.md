# OzmaSpan observation — experimental draft 1

`org.ozma.span/1` records one point observation about one edge of a revisioned
graph. The [schema](../../schemas/core/span-v1.schema.json) and the semantic
check below apply independently of any transport. Readers must explicitly
support this version to accept it. Reject unknown versions, extra members,
duplicate JSON member names and incomplete records. Validation has zero external
effects, including on failure. There is no automatic collection or replay.

## Reading one observation

The [service example](../../../conformance/golden/span-v1-positive.json) shows
all required members. Only the trace pair may be added. Identifiers are opaque,
case-sensitive ASCII strings matching `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}` in
full, including each graph field, `actor` and each predecessor component.

* `source` identifies the producer; `epoch` scopes its ID allocation across
  restarts. `source/epoch/id` identifies an immutable observation. Count an
  identical retransmission once; conflicting reuse of a key is an error.
  Preserve separate observations of repeated visits. `occurrence` groups a
  logical activity and `attempt` identifies a try within it.
* `graph` contains exactly `owner`, `id` and `revision`. Resolve `edge` only
  against that authorized historical definition. Leave unavailable pins
  unresolved. `direction` is `forward` or `reverse` relative to the defined
  edge. A [reverse inspection](../../../conformance/golden/span-v1-correlated.json)
  says nothing about execution of an inverse operation.
* `purpose` distinguishes inspection, search, planning, selection, execution,
  transport, interaction, transformation, verification, recovery, compensation,
  observation and replay. `phase` is started, completed or failed for that
  purpose. `basis` says whether the association was observed, inferred or
  declared. `actor` identifies a role. `coverage` (complete, partial or unknown)
  describes the producer's local claim. Even complete coverage cannot establish
  an end-to-end outcome. Missing data leaves the corresponding activity unknown.
* `time_ns` and `observed_ns` are event and observation times in Unix nanoseconds,
  respectively. Encode each as a canonical ASCII decimal string from `1` to
  `18446744073709551615`, without padding or sign. Clocks can disagree.
* `predecessors` lists zero to 128 unique `source/epoch/id` strings asserting
  causal precedence. **Reject a reference equal to this observation's own key**
  after schema validation. A single record cannot establish reference existence
  or rule out longer cycles. Assemblers must leave missing references unresolved
  and reject causal cycles. Array order, timestamps and shared trace context
  alone establish no causal order.
* Optional `trace_id` and `span_id` correlate with an ordinary trace and span.
  Supply both or neither. Use 32 and 16 lowercase hexadecimal digits respectively;
  neither value may be all zeros.

## Trust and scope

An observation grants no authority. It cannot authenticate a producer, authorize
graph access, dispatch an effect, replace an owner receipt or certify fulfillment.
Apply independent disclosure policy before resolving or exporting even opaque
identifiers. This draft defines no collector, graph store or OpenTelemetry binding.

The [Python reference](../../../python/ozma_sdk/span.py) validates one decoded
object (`validate`) or JSON input (`validate_json`). The [negative vectors](../../../conformance/golden/span-v1-negative.json)
include a self-reference that requires the semantic check. From the SDK root run
`PYTHONPATH=python python3 -m unittest discover -s conformance/suites/python -p test_span.py`.
