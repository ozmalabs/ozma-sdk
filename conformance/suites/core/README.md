# Draft core semantic fixtures

From the SDK root, use a Python 3.11+ virtual environment and install the
pinned conformance dependencies and the Python SDK:

```sh
python -m pip install --require-hashes --only-binary=:all: -r conformance/requirements-ci.txt
python -m pip install --no-build-isolation --no-deps ./python
python -m unittest discover -s conformance/suites/core -v
```
Python 3 and its standard library are sufficient. The JSON vectors pin their
inputs and expected results. The test evaluator is a small fixture oracle,
not a production resolver or a normative implementation algorithm. Outcomes
described by provider doubles are not evidence of physical performance.

Run the standalone JavaScript lighting consumer with
`node --test conformance/suites/core/lighting-consumer.mjs` (Node 20).
It reads the same golden vectors without importing the Python oracle or runtime.
This is cross-language fixture evidence for the pinned policy only.

The local lighting suite tests the published profile. Cross-profile vectors
exercise draft identity/privacy, physical/energy and institutional/time
boundaries without freezing independently versioned domain schemas.
The [host hardware vectors](../../golden/host-hardware-draft.json) add scoped
correlation, time-indexed bay occupancy and partial thermal aggregates. They
operate on normalized synthetic reports rather than invoking collectors.

The [signal routing vector](../../golden/signal-routing-draft.json) supplies
candidate pipelines directly. The Python suite and
`node --test conformance/suites/core/routing-consumer.mjs` compare the
admissible set under permission and aperture bounds, then exercise two
qualifying ranking policies. Neither exercises pipeline discovery,
negotiation, or providers.
