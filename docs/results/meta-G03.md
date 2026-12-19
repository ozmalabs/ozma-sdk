# G03 · Explicit rationale and prose anchors

From the SDK root in the core conformance environment:

```sh
python3 -B tools/sdk_rationale_report.py
PYTHONPATH=python python3 -B -m unittest discover -s conformance/suites/core -p 'test_sdk_rationale*.py'
PYTHONPATH=python python3 -B -m unittest discover -s conformance/suites/core -p 'test_sdk_prose_anchors.py'
```

The report joins the explicit [inventory](../../spec/meta/rationale.json) to
the graph's `explained_by` edges and the [section index](../../spec/meta/prose-anchors.json).
Both records cite lines 127–137 of the [lease draft](../../spec/prose/core/resource-lease.md#enforcement-observation-and-event-identity).
The principle is inherited identity for an embedded observation. The decision
is to carry `kind` and `leaseId` on the standalone event. Swapping the two
associations fails even though their source section is identical.

Observed: two mapped rules, no missing rationale and no orphan in the one
declared draft. Five invariants remain unmapped: `application.task`,
`instruction.acceptance`, `interface.application`, `interface.control` and
`resource.lease`. This report makes no claim about undeclared drafts. It does
not turn prose links into dependencies. Supersession, missing text and orphan
reporting are exercised with synthetic inputs; no historical replacement is
asserted for the lease records. Cycles, dangling references and changed input
digests fail validation. Use a clean pinned checkout; digest rechecks do not
provide an atomic filesystem snapshot.

For rollback revert the report, tests, event classification and G03 completion
entry together. Retain the earlier structural checks and withhold G03 evidence.
