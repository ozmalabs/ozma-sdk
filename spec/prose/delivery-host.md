# Constrained application delivery: decision and execution plan

## Research and scope

The existing [Ozma Apps contract](apps-architecture.md) describes widgets,
bindings and alternative render targets. Test whether a single host can make
many such compositions available without resident per-app services.

* [Plan 9 namespaces](https://plan9.io/sys/doc/names.html): construct each
  visible collection from the caller's grants. Route variable-depth resource
  names as bindings; never convert URL segments into host filesystem paths.
* [Knative autoscaling](https://knative.dev/docs/serving/autoscaling/): separate
  availability from live execution. Use client calculation and rendering,
  shared storage and request-scoped built-in operations on this small host.
  No container scheduler is required for these operations.
* [Browser origin rules](https://developer.mozilla.org/en-US/docs/Web/Security/Same-origin_policy)
  and [cache control](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control):
  one trusted renderer, declarative inputs only, immutable named public assets,
  private no-store plans and data. Do not load arbitrary same-origin app code.
* [SQLite WAL](https://sqlite.org/wal.html): keep the catalog and state local,
  perform version-checked updates in short transactions, use indexed grants.
  Leave package images immutable and read only the selected resource blocks.

## Gates

1. Admit pinned packs offline. Resolve one endpoint into different plans
   per principal. Allow registration without restart. Keep mutable state
   outside the application image and log decisions separately from outcomes.
2. Deliver ten working browser tools. Verify application switching, saved state,
   conflicts, deep range reads, host-scoped actions, tenant isolation and denial.
3. Measure 1/10/100/1000 registered identities with the same active workload,
   one CPU and 512 MiB address-space ceiling. Target host RSS below 256 MiB,
   one listener, zero idle application children. Report startup, latency,
   memory and disk. Distinguish alias-heavy catalogs from unique applications.
4. Publish reproducible commands and limitations. Physical low-memory boards,
   internet exposure, third-party executable isolation, offline sync and
   production identity integration require independent qualification.

## Run the reference host

From the SDK checkout with Python 3.11+:

```sh
export PYTHONPATH=python
python3 -m ozma_sdk.delivery init ./demo --count 10
python3 -m ozma_sdk.delivery serve ./demo --port 8080
```

Open `http://127.0.0.1:8080/` for the anonymous calculator. Visit `/login`
to enter a local account from the private `demo/accounts.json`. Use separate
browser profiles for different users: browsers cache HTTP Basic credentials.
Alice opens a dashboard composed from a widget pack. Bob opens Markdown and
cannot access monitoring. `other.alice` illustrates a separate principal with
a narrower grant. Use `Accept: application/json` on `/` for a machine plan.
The shared shell switches tools through `/plan?app=ID` with paginated app
lists (`offset`, 100 per page). It cannot load script from app manifests.

The demo provides a browser calculator; private notes, Markdown, contact and
calendar records; read-only file and photo views; widget cards; host status;
and a report over the last 256 caller operations. The report uses a fresh
fixed Python subprocess with a five-second timeout, at most two concurrently.
The operator selects the code; a process is not an isolation sandbox.
File apertures use single bounded byte ranges (1 MiB per response). Mutable
state lives in shared SQLite tables keyed by principal and application, with
64 KiB request limits and version conflicts (409). The rolling events table
records selected pin, principal, application, operation and intended response
status before transmission. It does not prove client receipt or rendering.

### Register while serving

```sh
python3 - <<'PY'
from ozma_sdk.delivery import bundle
print(bundle('journal.ozro', [dict(id='journal', kind='notes', title='Journal')]))
PY
python3 -m ozma_sdk.delivery admit ./demo journal.ozro --pin "$PIN" \
  --app journal --user alice --capability notes
```

Use an authenticated pin. Admission adds a new ID, verifies the image and
bindings, and separately grants the requested built-in operation. Refresh
the plan to discover the app. Only a trusted operator controls the host
directory. The demo fixture generator supports 1–1000 IDs; additional packs
can be admitted independently. Hosts use one loopback listener and at most
eight request handlers. This is a local SDK reference implementation using
Python's development HTTP server. Do not expose it on the internet. Production
work includes TLS, identity and revocation, tenant administration, stronger
request isolation, durable audit and data migration. It has no OzmaOS daemon
dependency. No live model is used for serving.

## Qualification

```sh
python3 tools/bench_delivery.py
PYTHONPATH=python python3 tools/check_delivery_browser.py
PYTHONPATH=python python3 -m pytest -q conformance/suites/python/test_delivery.py
```

Browser qualification needs Playwright and Chromium (`OZMA_CHROMIUM` can
override its executable). Linux benchmark: one CPU affinity, 512 MiB RLIMIT_AS
on the server, separate catalog initialization, 5 warmups then 50 sequential
anonymous plan reads and 60 authenticated reads across three principals and
four clients. A single illustrative run on a shared development host follows.
The same ten renderer kinds repeat across distinct IDs in a single native
pack. This measures catalog overhead, not unique application code or maximum
throughput. RSS samples exclude browsers, filesystem cache and the OS. The
benchmark does not invoke the report worker. Timings include local HTTP and
event recording. [Raw results](delivery-host-results.json).

| IDs | Startup ms | Idle KiB | After mixed KiB | Sequential p50 / p95 ms | Mixed p95 ms |
|---:|---:|---:|---:|---:|---:|
| 1 | 53.3 | 24768 | 26304 | 16.5 / 29.5 | 133.7 |
| 10 | 55.6 | 24768 | 26496 | 21.7 / 26.7 | 341.4 |
| 100 | 78.9 | 24768 | 26496 | 23.3 / 34.7 | 56.3 |
| 1000 | 76.1 | 24960 | 27072 | 22.2 / 27.6 | 200.1 |

All four runs had zero idle application children. Concurrent latency varied
substantially. Profile per-request database connections and synchronous
event writes before increasing concurrency or targeting flash storage.

## Declarative applications and offline workspaces

```sh
python3 -m ozma_sdk.delivery bundle records.ozro examples/authoring/delivery-records.json
python3 -m ozma_sdk.delivery admit ./demo records.ozro --pin "$PIN" --app inventory --app repairs --user alice --capability records
python3 -m ozma_sdk.delivery revoke ./demo --user alice --app repairs
```

The records interpreter shares rendering, search, sorting and validation.
It supports 32 fields, 512 rows within the existing request budget, typed
constraints, intra-collection references and named choice transitions.
Transition fields start at their first option. Deletion is allowed unless a
remaining record references the deleted ID. These are collection edits,
not a tamper-proof business workflow. Each accepted state write commits the
new value, causal OzmaDelta point and [outbox event](ozmaqueue.md) together.
GET `/changes/APP?after=0` returns scoped digest receipts, not previous values.
Monitor queue and ledger growth. Revocation gates subsequent server requests.

Notes and Markdown allow one opt-in workspace per browser profile. The service
worker stores the public shell and hashed assets; IndexedDB holds the selected
plan and document in plaintext. Use a dedicated trusted profile. Anyone with
profile access can read it, even after server revocation. While enabled, edits
are drafts until **Sync draft**. Reconnection checks identity, revision, grant
and server version; conflicts retain the local draft for manual reconciliation.
Copy out changes before clearing local data. This transfers a whole changed
document, not block deltas. Do not edit the same local draft in multiple tabs.

`serve --cert CERT --key KEY` enables TLS 1.3 on loopback. Use trusted local
certificates; the reference Python host is still unsuitable for public exposure.
The browser qualification now includes the two example record collections,
offline reload and conflict retention. [Memory sweep](delivery-memory-limits.json):
`tools/bench_delivery.py --counts 1000 --memory-mib N` for N=128,256,512,1024,2048,
one CPU, MALLOC_ARENA_MAX=1. These are process limits on a development host;
no physical ARM, power-loss, energy or flash-wear qualification is implied.
Browser checks covered all ten views and three principals. HTTP checks cover
stale writes, scoped state, range requests, denied actions, grant separation
and registration of a 120-level path while the server is live.
