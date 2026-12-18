# G01 · Offline graph and invariant ledger v1

Run `PYTHONPATH=python python -B -m pytest -q -p no:cacheprovider conformance/suites/core/test_sdk_graph.py`
from the SDK root in the conformance environment. The positive controls build
the registry graph and exercise its public readers. Negative controls mutate
isolated inputs and snapshots.

* The ledger has exactly `version` (integer 1) and `rules` (nonempty array).
  `build` checks required and allowed rule keys, bindings and record fields.
  The registry refuses ambiguous identifiers. Schema traversal rejects nested
  `$id` and unsupported anchor and dynamic reference scopes.
* The graph has exactly `version` (integer 1), `sources` and `nodes` (objects)
  and `edges` (array). `validate_graph` checks relative source names, digest
  syntax, node IDs and kinds, edge fields, uniqueness and endpoints at build
  completion. Call it explicitly for a detached snapshot. Reader envelope
  checks alone accept a null node or an edge without a target; the full check
  rejects both. Neither check authenticates a source or verifies its freshness.
* Conformance separately compares the built graph against
  `conformance/golden/sdk-graph-coverage-v1.json`: seven rule IDs with their
  subjects, pointers and semantic dependencies, plus 39 alias/path pairs.
  Removing a rule or dependency can still yield a structurally valid graph.
  Require the coverage test and review fixture changes with their rationale;
  never regenerate expectations from the candidate during acceptance.

At `c48d0f7` the 244 nodes and 1,418 edges matched `648bc31`. Only the
indexed graph test source digest changed. These checks cover the reviewed
corpus and supported schema keywords. They do not qualify runtime consumers,
prove all node attributes semantically correct or authorize dispatch.
