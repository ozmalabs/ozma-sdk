# OzmaDS analytical warehouse and object publication

This local Python reference separates stored data from analytical compute. Each SQL step runs in a fresh in-memory SQLite database containing only its declared inputs. Independent warehouses can share pinned, immutable tables and run different queries or resource limits. It uses SQLite SQL and local resources. It has no Snowflake wire protocol, distributed scheduler or tenant isolation.

## Run the two-source report

From the SDK root with Python 3.11+ and SQLite serialization support:

```sh
export PYTHONPATH="$PWD/python"
work=$(mktemp -d)
python3 examples/warehouse/run.py "$work/data.db" --seed --publish reports --expected 0
```

The [recipe](report.json) joins orders with prices on SKU, groups revenue by region, filters with a bound parameter, then ranks the totals in a second query. The expected output is North 500 and South 300 (cents). `--seed` requires a new database and initializes three strong buckets. Without `--seed` the runner uses an existing authority. Use `--recipe FILE` to supply a trusted definition. Add `--mount DIR` to expose the result through [read-only FUSE](../ozmafs/README.md).

```sh
mkdir "$work/mnt"
python3 examples/warehouse/run.py "$work/data.db" --mount "$work/mnt" &
# Once mounted:
cat "$work/mnt/csv/leaderboard.csv"
sqlite3 -readonly "$work/mnt/reports.sqlite" 'SELECT * FROM leaderboard ORDER BY position;'
fusermount -u "$work/mnt"
```

The published prefix `reports/<report digest>/` contains `manifest.json`, `reports.sqlite`, and CSV and JSON for each selected output. Use the [S3 adapter](../ozmafs/s3.md) on the same database to fetch them. Publication is one transaction against the expected destination bucket frontier. It does not require the source buckets to remain current. Separate S3 requests may observe different publication times. The manifest describes an input vector, with no global cross-bucket atomic snapshot. Revisions within an atomic write batch cannot be opened as intermediate historical snapshots.

## Compose and branch

```python
from ozma_sdk.ozmads_objects import Objects
from ozma_sdk.warehouse import Table, Query, Warehouse

db = Objects('data.db')  # use the path printed or selected above
orders = db.snapshot('orders')
sales = Table.json_records(orders, 'sales.json', ('sku', 'qty'))
prices = Table.records('example:prices:1', ('sku', 'cents'), [{'sku':'A','cents':250}])
warehouse = Warehouse({'sales': sales, 'prices': prices})
queries = {'value_by_sku': Query(('sales','prices'),
    'SELECT sku, sum(qty*cents) AS cents FROM sales JOIN prices USING(sku) GROUP BY sku ORDER BY sku')}
result = warehouse.run(queries)
experiment = warehouse.fork(prices=Table('example:prices:2', ('sku','cents'), (('A',300),)))
print(result.tables['value_by_sku'].rows, experiment.run(queries).tables['value_by_sku'].rows)
```

Use `Table.objects(snapshot)` for metadata, or `include_body=True` for raw objects. Register any authorized rows with `Table.records(point, columns, records)` or feed `result.tables` to another warehouse. Set `at` on a recipe source to a retained strong bucket frontier for time travel; omitting `key` selects the object metadata table. The runner pins each distinct `(bucket, at)` once. Forking shares input tables in memory and permits substitutions without changing their source. Input names and projected column aliases must be simple identifiers. Bind explicit values, alias expressions and use `ORDER BY` when row order matters. Only reachable steps run. Cycles, unknown dependencies and duplicate relation names fail. The manifest records source points and digests, engine version, input dependencies, recipe hashes and result hashes. Keep the original recipe to rerun it. Treat the manifest as sensitive provenance.

Per-step defaults: 10,000 output rows, approximately two million SQLite VM instructions and 32 MiB of result values. Inputs, intermediate tables and outputs are materialized in memory. These bounds do not form a security sandbox or guarantee total memory use. Use trusted recipes and authorize all data before registration. Each published object is limited to 16 MiB. JSON uses a header row followed by rows and `$binary` base64 wrappers; CSV escapes formula-leading cells and has weaker type fidelity. Use the SQLite image for typed results.

## Concurrent and remote compute

Pass a `ThreadPoolExecutor` or `ProcessPoolExecutor` as `executor=` to `Warehouse.run` to parallelize ready stages. Each stage receives only its declared inputs. Failure propagates to the coordinator and queued tasks are cancelled where possible. Already running work may finish. Only the coordinator publishes results.

For separate worker endpoints, create `worker.json` on each worker with `cert`, `key` and `ca` paths relative to that file and `clients` containing the authorized coordinator certificate SHA-256 fingerprints (lowercase hex over DER bytes). Use a private CA, distinct keys and server certificates with the appropriate DNS/IP subject alternative names. Start each with `PYTHONPATH=python python3 -m ozma_sdk.report_worker worker.json --port 9443`. The default host is loopback. Use `--host` only on a protected network.

```python
from concurrent.futures import ThreadPoolExecutor
from ozma_sdk.report_worker import RemoteSQL

remote = RemoteSQL([('worker-a.example', 9443), ('worker-b.example', 9443)],
                   cert='coordinator.pem', key='coordinator.key', ca='workers-ca.pem')
with ThreadPoolExecutor(max_workers=2) as pool:
    result = warehouse.run(queries, executor=pool, execute=remote)
```

Workers process one request at a time; the client assigns requests round-robin. The wire format is JSON with base64 binary values. Each request and response is limited to 8 MiB. SQLite versions must match. The server refuses budgets above 10,000 output rows or two million VM steps. The caller checks the request digest echoed by its authenticated worker. This catches misassociated responses; it does not independently prove SQL execution. Use only trusted compute peers authorized for all data, recipes and parameters sent. There is no automatic retry, sandbox, distributed scheduler or confidentiality from the worker itself. The [endpoint test](../../conformance/suites/python/test_report_worker.py) uses two disposable loopback servers.

## Review and publish object edits

```python
from pathlib import Path
from ozma_sdk.object_sessions import BucketSessions

sessions = BucketSessions(db, 'orders')
root = Path('private-sessions')  # new trusted directory
sessions.init(root)
work = sessions.checkout(root, 'alice')
# Edit files/ under work, commit Git changes under git/, or update files.body in objects.sqlite.
views = ['alice:files', 'alice:git', 'alice:sqlite']
preview = sessions.candidate(root, views)
print(preview['state'])
# After review:
sessions.candidate(root, views, publish=True, expected=preview['candidate'])
```

This edits existing object bodies only. Each view starts at the same strong bucket point. Commit Git edits before import, preserve SQLite `path` and `point`, and stop writers during collection. Different keys merge; equal edits coalesce. Conflicting bytes or a deleted key reject the batch. A direct native or S3 write invalidates an old preview. Preview again to incorporate independent changes. The provider checks the head again at commit. `collect()` contains base64 edits; keep it private. Working copies are trusted local inputs and separate from read-only mounts.

## Contract-gated writes

Use `Contract` when a boolean success alone is insufficient. The authority persists the rule, model, exact claim and allowed methods on creation. All writers must return a matching evidence-bearing `Approval`, including after a restart. Query `protected.contract('program')` for the requirements. An unavailable verifier, mismatched model, weaker claim or disallowed method blocks publication. Rule implementations and evidence references must come from the trusted provider. Matching labels alone cannot establish correctness.

```python
from ozma_sdk.ozmads_objects import Approval, Contract, Objects

policy = Contract('rust-all-u8-v1', 'pure-u8-to-bool',
                  'all u8 inputs: admit(n) iff n <= 8', ('exhaustive-const-evaluation',))
# Bind a trusted verifier which checks the actual candidate and returns
# Approval(method, claim, evidence, model=policy.model) only on success.
# protected = Objects('data.db', validators={policy.rule: verifier})
# protected.create('program', rule=policy)
```

For simpler contracts that permit boolean decisions, pass the rule ID directly:

```python
from ozma_sdk.graph_admission import code_gate

# verify is supplied by a trusted provider: (language, source_bytes) -> bool or Approval
protected = Objects('data.db', validators={'program-v1': code_gate('program.json', verify)})
protected.create('program', rule='program-v1')
```

Choose the rule at creation of a new strong bucket. The rule ID persists. A verifier must be bound by the trusted service for each writer; never let a client choose the implementation of an existing rule. A missing or throwing verifier blocks publication. Plain buckets remain ungated. A raw validator receives the complete proposed map of keys to immutable bytes, including effects of deletion, and must return exactly `True` or `Approval(method, claim, evidence)`. `code_gate` additionally requires a single well-formed graph-authoritative document and checks the selected projection. Supply a raw validator for cross-file or history-specific contracts. Generic preview describes the proposed state; actual validation runs before commit outside the write lock. The rule and base are checked again in the transaction. Failure leaves the previous revision unchanged. `approval(bucket, frontier)` retrieves an explicit approval recorded with that commit.

The contract defines what must be established. It can require structural validity, compilation, selected tests, exhaustive evaluation or an independently checked proof of a universal property. State model, assumptions, trusted verifier and coverage explicitly. The SDK records the verifier's assertion and evidence reference; it does not check arbitrary proof systems itself. The [Rust conformance test](../../conformance/suites/python/test_graph_admission.py) contrasts two boundary checks with compile-time evaluation of all 256 values of a pure `u8` function. Keep external contracts outside writable candidate data. Never compile or execute anonymous uploads on the local demonstration server. Use an isolated verifier for untrusted code. Direct database access is privileged and outside this enforcement boundary.

## Integer predicate proof

With the optional `z3-solver` Python package installed, an authority can require equivalence to a trusted predicate over every mathematical integer:

```python
from ozma_sdk.graph_admission import z3_contract_gate
from ozma_sdk.ozmads_objects import Objects

rule, validate = z3_contract_gate('program.json', 'n <= 8', rule='admission-limit/1')
objects = Objects('proof.db', validators={rule.rule: validate})
objects.create('predicates', rule=rule)
```

The bucket must contain only the specified graph-authoritative document. The selected projection must be one expression marked `python` or `python3`. The verifier parses a restricted language without evaluating Python: integer variable `n`, integer literals, unary signs, addition, subtraction, multiplication by a literal, integer comparisons and boolean `and`, `or`, `not`. Both candidate and specification must be predicates. It asks Z3 whether a counterexample exists and approves only an unsatisfiable difference. Unsupported syntax, inconclusive checks and missing solvers cannot publish. The default solver timeout is one second; inputs are limited to 4,096 characters and 256 syntax nodes each.

The evidence digest identifies the projected bytes and trusted specification. It is not a standalone proof certificate. Trust depends on the translation and solver. This establishes the selected predicate's behavior in the declared integer model only. See [tests](../../conformance/suites/python/test_graph_proof.py).
