# Native queue worker (Linux)

`ozma-queue` is a trusted, local Rust worker for the durable queue database. Build it with:

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml -p ozma-queue
```

Keep the database and executable in a private directory. The native CLI accepts one JSON request per invocation on stdin (at most 1 MiB), with `{ "channel": "...", "operation": "...", "args": {...} }`, and writes `{ "status": ..., "body": ... }` to stdout. Always inspect the JSON `status`; a successful process exit alone does not mean the operation succeeded. For example (no credentials or lease token shown):

```sh
printf '%s\n' '{"channel":"mail","operation":"counts","args":{}}' | rust/target/release/ozma-queue /srv/private/queue/queue.db
```

Status `400` means malformed input/request; `409` means a stale lease or conflicting state; `413` means the raw queued message body exceeds 1 MiB; `503` means unavailable. Native `--init` creates or upgrades the database; Python's `OzmaQueue` can also migrate it. For a brand-new database, native initialization can create it directly:

```sh
umask 077
install -d -m 700 /srv/private/queue
rust/target/release/ozma-queue /srv/private/queue/queue.db --init
```

Initialization is also supported before Python migration. Protect the directory and database from other users; this interface is trusted-local only and is scoped by channel, not principal. Lease tokens are private capabilities: never log, publish, or return them to users.

## Operations

All operations use the request envelope above. `claim` accepts optional `seconds` (default 30); its body is `null` when no item is available, otherwise `{id,body:[u8],token,attempts,completed,total,checkpoint}`. If the raw queued message body exceeds 1 MiB, claim returns 413. Body byte arrays expand on the JSON wire because each byte is represented as a JSON number. `progress` accepts `{id,token,completed,total?,checkpoint?,seconds?}`; a result with `running: false` means stop immediately and do not perform further work. `settle` accepts `{id,token,success,delay?}`. `pause` and `resume` accept optional `id`; `cancel` accepts `id`; and `reorder` accepts `expected` and `order` arrays. Interrupting an operation with `interrupt: true` yields `requested`. Reorder compares the complete `expected` array against current order, and accepts at most 4096 entries.

Native administrative operations include:

- `enqueue`: `{id,body:[u8],due_ns?,expires_ns?}`; body arrays expand on the JSON wire (each byte is a JSON number).
- `counts`: no required arguments.
- `configure`: `{max_items?,max_bytes?,slots?}`; each call replaces all limits, so omitted limits are cleared.
- `drain` and `retire` apply their queue lifecycle action; `redrive` requires `id` to identify the item to redrive.
- `discard_dead`: requires `id` to identify the dead item.

The worker uses the same `max_attempts` default (5) as Python. It does not execute user code. Python remains responsible for scheduling, broker adapters, and handling irreversible effects. Queue leases and retries do not provide exactly-once effects.

## Preemption and recovery

Python scheduling and broker adapters should decide when to claim work. A worker claims an item, performs bounded work, and reports progress using its lease token. If progress reports `running: false`, stop immediately. Pause, cancel, and reorder are coordination requests; do not treat them as proof that an external effect was undone. After a crash, an uncompleted lease becomes eligible for recovery according to queue lease/attempt policy; workers must tolerate retries and make external effects idempotent where possible. Settle success only after the operation is complete, and use delay for an intentional retry. Never embed irreversible effect policy in the native queue worker.
