# Draft core semantic fixtures

Run from the SDK root: `python3 -m unittest discover -s conformance/suites/core -v`.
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

The [crypto suite test](test_crypto_suite.py) validates the
`org.ozma.crypto-suite/1` registry and `org.ozma.crypto-policy/1` schemas,
checks registry cross-entry rules, and evaluates the
[policy vectors](../../golden/crypto-policy-v1.json) (signature sets,
negotiation, framing, RFC 8785) with its own oracle. It needs the
`referencing` package that `jsonschema` 4.18+ installs. The Rust crate
`ozma-crypto-suite` runs the same vectors and the
[known-answer vectors](../../golden/crypto-kat-v1.json) on each backend; the
Python test recomputes only the hash, HMAC and HKDF answers.
