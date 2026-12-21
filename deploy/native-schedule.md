# Native scheduler deployment

`ozma-schedule` is intended to be invoked as a short-lived systemd oneshot, not
as a daemon. The example timer invokes it every 30 seconds. Install the service
and timer as `ozma-schedule.service` and `ozma-schedule.timer`; provision the
`ozma-schedule` user and install the binary at `/opt/ozma/bin/ozma-schedule`.
The unit uses a private state directory and strict systemd hardening, and denies
network access. The database is `/var/lib/ozma-schedule/jobs.sqlite`.

Build both binaries with `cargo build --locked --release --manifest-path rust/Cargo.toml -p ozma-queue`. Install `ozma-actions` alongside `ozma-schedule`. After provisioning the service account and group, initialize the shared queue and actions database:

```sh
sudo install -d -o ozma-schedule -g ozma-schedule -m 700 /var/lib/ozma-schedule
sudo -u ozma-schedule /opt/ozma/bin/ozma-schedule \
  /var/lib/ozma-schedule/jobs.sqlite --init
```

The CLI accepts one JSON object on stdin, `{ "operation": "...", "args": {} }`,
and prints a JSON response with `status` and `body`. Check `status` (200 means
success); do not treat a successful process exit alone as operation success.

Supported job operations include `create` with `{id,channel,body,interval_ns,
start_ns?,grace_ns?,single_flight?}` (`body` is an array of byte values), plus
`pause`, `resume`, and `cancel` with `{id}`. `tick` accepts `{limit:100}` by
default. Scheduling uses shared Rust/Python UTC semantics and latest-only
catch-up: missed intervals do not produce a burst of stale jobs.

Reports are distinct from ordinary scheduled jobs. `report-create` accepts
`{id,route,generation,text,interval_ns,start_ns?}` and requires a prebound route
in the **same** database. `report-pause`, `report-resume`,
and `report-cancel` each accept `{id}`. An invocation with `--activate` ticks
jobs and then activates due reports through the bound action route. A JSON
`activate` request processes reports only. The scheduler considers up to 32
due reports and 32 pending executions per pass. Use dedicated routes for
scheduled reports: activation can process other queued actions on that route.
Pausing or cancelling future occurrences does not retract an action that has
already been published. Queue capacity or a closed channel skips that interval.
Unexpected database errors roll back the affected transaction.

Example for a fresh database (use the generation returned by `bind`):

```sh
db=/var/lib/ozma-schedule/jobs.sqlite
echo '{"operation":"bind","args":{"route":"daily","tenant":"local","principal":"alice","resource":"notes"}}' | sudo -u ozma-schedule /opt/ozma/bin/ozma-actions "$db"
echo '{"operation":"report-create","args":{"id":"example","route":"daily","generation":1,"text":"Hello world","interval_ns":86400000000000}}' | sudo -u ozma-schedule /opt/ozma/bin/ozma-schedule "$db"
sudo -u ozma-schedule /opt/ozma/bin/ozma-schedule "$db" --activate
```

After installing the units and checking the first activation, use
`systemctl daemon-reload` and `systemctl enable --now ozma-schedule.timer`.
The timer starts the worker; `tick` only publishes ordinary messages. Their
consumers must be provided separately.

Operational recovery and reconciliation are manual. Follow
[`native-actions.md`](native-actions.md) to inspect, recover, and reconcile action
state; do not assume that restarting the timer resolves uncertain report
outcomes. Review the route and generation before any manual reconciliation.
