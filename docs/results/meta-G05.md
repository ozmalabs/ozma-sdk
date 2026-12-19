# G05 · Offline binding comparison

Scope: the lease request in `conformance/golden/lease-request-binding-v1.json`
and the application in `conformance/golden/application-interaction.json`.
These checks detect differences. They do not qualify runtime compatibility.

| Input | Observations |
|---|---|
| Lease | The Rust example emits the reviewed request. Python compares emitted bytes after strict JSON parsing against the schema and expected value. TypeScript reads and writes the same vector. Controls include renamed fields, invalid enforcement, numeric bounds and absent versus empty claim receipt. |
| Application | Rust serde, Python's application model and a test-only TypeScript task reader round-trip the golden data. Renamed operation and non-boolean confirmation are rejected. Permissions may be empty but must be present. |
| Schema divergence | Rust serde accepts duplicate permissions, empty tasks and empty or null updates. Null becomes absent on serialization. Validate the original input before typed conversion when presence matters. |
| Semantic join | Python rejects an unknown owner enum at schema validation. A local slot with matching output or a service slot with incompatible output passes schema validation but fails the application constructor. |

Reproduce from the SDK root with core conformance dependencies, Cargo and
the locked TypeScript dependencies installed. The lease pipeline checks the
actual Rust output separately from the saved fixture tests.

```sh
cargo test --locked --manifest-path rust/ozma-interaction/Cargo.toml --test application_task_binding
cargo run --locked --quiet --manifest-path rust/ozma-interaction/Cargo.toml --example resource_lease | \
  PYTHONPATH=conformance/suites/core python3 -c 'import sys; from test_lease_request_binding import check_emitted_request; check_emitted_request(sys.stdin.buffer.read())'
PYTHONPATH=python python3 -m unittest discover -s conformance/suites/core -p 'test_*_binding.py'
(cd typescript && node_modules/.bin/tsx --test test/application-task-binding.test.ts && node_modules/.bin/tsx --test test/lease-request-binding.test.ts)
```

Observed: 6 Rust, 11 Python and 8 TypeScript binding tests passed and the
emitted request matched. No live grants, transport or host effects were tested.
If a vector changes, retain the failing example, reopen G05 and revert the
affected test or fixture change together with its evidence. No production pin
or runtime migration is part of this comparison.
