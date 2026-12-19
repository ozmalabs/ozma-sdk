# G06 · Offline semantic obligations

From a clean trusted checkout using the core conformance environment:

```sh
python3 -B tools/sdk_obligations.py
python3 -B -m unittest discover -s conformance/suites/core -p 'test_sdk_obligations.py'
```

The [catalogue](../../spec/meta/obligations.json) specifies preconditions,
postconditions, observations, source files and domain sizes. The report joins
each ID to an ordered input/expected digest, actual digest, mismatch count
and first counterexample. Exit 0 means all cases matched, 1 with a mismatch
report means a counterexample. A missing or incomplete report is unknown.
Record the checker and catalogue hashes alongside the revision. Changes to
assumptions, vectors, implementations or the checker require a fresh run and
independent review. A report by itself cannot authorize dispatch.

The reference comparisons cover 147 aperture replacements, 18 lease renewals,
16 permission combinations, seven session observations and twelve local edits.
The previous accumulating index at `92c6cec` falsely denied 36 histories.
For example, replace `{grant}` with `{link}`, then revoke `grant`. The target
must remain active under replacement semantics. A regression mutant retains
the obsolete reverse edges. The replacement also snapshots iterables so a
consumed generator cannot turn a missing dependency into an empty check.

Optional solver experiment: `z3 conformance/proofs/aperture-replacement.smt2`
should print `sat` then `unsat`. The first query finds a disagreement for the
old indexing rule. The second rules out disagreement for the replacement
equation under the stated Boolean premises. This checks an abstract transition,
not the Python code, machine instructions, concurrency or input authenticity.
The solver is optional and never upgrades a bounded result to a proof.

All five comparisons are offline. Local replay observes state and calls to
`invoke`; it cannot establish absence of arbitrary external I/O. Refusal checks
observe model state rather than an OS. Acknowledgement, missing evidence and
wrong scope cannot satisfy the picture requirement. No production compatibility,
lease issuance or live session is qualified. To roll back, revert the catalogue,
report, tests and plan entry together and withdraw their evidence. Retain the
reverse-index correction unless explicitly testing the older fixture.
