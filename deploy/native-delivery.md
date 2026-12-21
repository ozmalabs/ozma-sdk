# Experimental native delivery host (Linux)

`ozma-delivery` is an experimental Linux Rust loopback host for a limited set of live projections. It is not a production deployment or a replacement for the Python host.

## Build and run

Build from the repository root:

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml -p ozma-delivery
```

Provision the data root with the Python CLI first, including applying the host database migrations. The operator-managed `host.sqlite` in that root is used by the native host; do not expect the native process to provision or migrate it. For example, use the Python `Host(root, 0)` context while provisioning/migrating, following the Python host's normal setup procedure, and close it before starting the native process.

Then run:

```sh
rust/target/release/ozma-delivery ROOT PORT
```

`ROOT` is the provisioned data root. `PORT` is the listen port; `0` is allowed when an ephemeral port is desired. The host binds only to `127.0.0.1`.

## Scope and limitations

The host serves browser assets that are hash-addressed and embedded at compile time. It supports Basic authentication using existing random demo accounts, GET plan and verified OzmaPack range requests of at most 1 MiB, and state GET/PUT for Notes, Markdown, Contacts, Calendar, Writer, Sheets, Slides, Canvas, and Draw. `POST /invoke/draw` provides the live edit control in-process.

This is a loopback-only experimental host: it does not provide TLS or external hosting, shared boards, other projections, records, Ozagia, or monitor/report invocation. It makes no production-readiness or security claims. Operators must provision and migrate data with the Python CLI and keep the Python host available for capabilities not listed here.
