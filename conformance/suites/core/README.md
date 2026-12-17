# Draft core semantic fixtures

From the SDK root, use a Python 3.11+ virtual environment and install the
pinned conformance dependencies and the Python SDK:

```sh
python -m pip install --require-hashes --only-binary=:all: -r conformance/requirements-ci.txt
python -m pip install --no-build-isolation --no-deps ./python
python -m unittest discover -s conformance/suites/core -v
```
The JSON vectors pin their inputs and expected results. Each evaluator is a
small fixture oracle,
not a production resolver or a normative implementation algorithm. Outcomes
described by provider doubles are not evidence of physical performance.

For a standalone negative-path check, run `python -m unittest discover -s
conformance/suites/core -p test_authority_boundaries.py` and `node --test
conformance/suites/core/authority-consumer.mjs`. Both consume
[`authority-boundaries.json`](../../golden/authority-boundaries.json). Apply each
read override independently to `scoped-access-read.json`, using the fixture
clock and original pinned revision A. Receipt cases use one authorized instance
(`first`) and an existing `request-1`; revoked or foreign callers must get the
same denial even for a missing ID. These are bounded Q02/Q03/Q04/Q09 examples,
not proof of lease enforcement, crash durability or independent host behavior.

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

Run the graph Control, direct-owner incident and scoped Home Assistant draft
fixtures together from the SDK root with:

```sh
python -m unittest discover -s conformance/suites/core -p 'test_*_draft.py' -v
```

The independent vectors are [Control](../../golden/control-draft.json),
[incident response](../../golden/incident-direct-owner-draft.json), and
[Home Assistant observation](../../golden/home-assistant-observation-draft.json).
The inputs and expected outcomes can be consumed without the Python oracles;
the Home Assistant record shape also has a standalone schema. These tests use
fictional observations, policies, and providers. Live evidence and rollout
gates are tracked separately by the runtime plans.

The [instruction map vectors](../../golden/instruction-map-draft.json) check
the draft schema in strict and proposal modes. With `OZAGIA_ROOT` set to an
Ozagia checkout, the suite also runs Ozagia's validator on every vector, gold
brief map and L2 compile target, and fails on any disagreement not recorded in
the vectors:

```sh
OZAGIA_ROOT=../ozagia python -m unittest discover -s conformance/suites/core -p test_instruction_map.py -v
```

The [crypto suite test](test_crypto_suite.py) validates the
`org.ozma.crypto-suite/1` registry and `org.ozma.crypto-policy/1` schemas,
checks registry cross-entry rules, and evaluates the
[policy vectors](../../golden/crypto-policy-v1.json) (signature sets,
negotiation, framing, RFC 8785) with its own oracle. It needs the
`referencing` package that `jsonschema` 4.18+ installs. The Rust crate
`ozma-crypto-suite` runs the same vectors and the
[known-answer vectors](../../golden/crypto-kat-v1.json) on each backend; the
Python test recomputes only the hash, HMAC and HKDF answers.
