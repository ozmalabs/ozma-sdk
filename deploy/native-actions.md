# Native actions (trusted local Linux)

The local Linux worker runs one built-in operation, `text.report`. It counts UTF-8 bytes, Unicode scalar values, whitespace-separated words and lines in the submitted text. It never opens a file named by the payload. Use a dedicated database and trusted local processes. The route's tenant, principal and resource are operator-supplied labels. Anyone with write access to the database can alter routes and action state.

Build the locked release binary and initialize a dedicated database:

```sh
cargo build --locked --release --manifest-path rust/Cargo.toml -p ozma-queue
umask 077
install -d -m 700 /var/lib/ozma
rust/target/release/ozma-actions /var/lib/ozma/actions.sqlite --init
```

The database operator should protect the database and binary access. For normal calls, start one process per request and pass one JSON object on stdin with `operation` and `args`. The process writes `{ "status": ..., "body": ... }` to stdout. **Always check `status`** before using `body`; a process exit alone is not a successful action result. Do not concatenate requests into one process.

Examples below use route `words`, tenant `local`, principal `alice`, resource `notes`, and a fixed `text.report` handler. They illustrate the JSON request body; use the local binary and same database path for each invocation:

```jsonl
{"operation":"bind","args":{"route":"words","tenant":"local","principal":"alice","resource":"notes"}}
{"operation":"submit","args":{"route":"words","generation":1,"action_id":"report-1","payload":{"text":"Hello world"}}}
{"operation":"run-once","args":{"route":"words","generation":1}}
{"operation":"state","args":{"action_id":"report-1"}}
```

Use the generation returned by `bind`. The channel is `actions:words`; action IDs must be unique across the database. `run-once` checks previously admitted ready work first. Otherwise it tries to admit one message. A null result means no action ran. The caller controls how often to invoke it. The CLI accepts up to 1 MiB per request and 60,000 UTF-8 bytes of text. Optional `due` and `expires` values are Unix nanoseconds.

For separate steps, `admit` takes a route and generation, then `start` takes an action ID (`action_id`) and optional `seconds` (default 30). Pass the returned lease object to `renew` or `execute`. Keep tokens private. `revoke` takes a route and prevents new execution under that generation. `cancel` takes `action_id` and `actor`; a running handler may still finish.

After a crash, call `recover` with `{}`. An expired claim becomes ready again. An expired running or cancellation-requested action becomes uncertain. Use `reconcile` with `action_id`, `actor`, `evidence` and `outcome` (`finished`, `cancelled` or `ready`). Only choose `ready` when the evidence supports retrying. `state` returns the result and up to 256 receipt kinds in chronological order.

This local trusted-operator model makes no claim to remote authorization, exactly-once execution, or safe execution of untrusted code. External effects can be ambiguous after interruption and require evidence-based reconciliation.
