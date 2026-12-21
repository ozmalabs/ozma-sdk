# Ozma Delivery — experimental loopback deployment

This is a production-oriented systemd unit for a deliberately limited, **experimental loopback-only** service. It is not a claim of internet-facing readiness, and the unit's network restrictions are not a substitute for application authorization or an operator-controlled TLS boundary. Keep clients on the host/loopback; if remote access is required, put a separately operated, authenticated TLS endpoint in front of it and review that boundary. Do not expose this service directly to a network.

## Operator boundary and prerequisites

An operator is responsible for installing and updating the Python package/environment and projection binary at the exact paths in the unit, host security, TLS termination if applicable, account lifecycle, admission decisions, backups, restore validation, and monitoring. This document does not install anything, access a host/network, or delegate these actions to agents.

Build the native projection provider from the repository with:

```sh
cargo build --locked --release --manifest-path rust/Cargo.toml -p ozma-projections
```

Arrange the resulting binary at `/opt/ozma/bin/ozma-projections`, and install the supported SDK in `/opt/ozma/venv`. Create a dedicated locked-down `ozma-delivery` system account and group (no interactive shell, no login, no unrelated memberships); make the service executable and dependencies readable/executable by that account. The unit uses systemd `StateDirectory=ozma-delivery`, owned by that account with mode 0700, for mutable service state. It runs non-root, with umask 0077, resource limits, SIGTERM on stop, strict filesystem/kernel hardening, and IP filtering allowing loopback only. Verify the network filter behavior on the target systemd/kernel before relying on it.

Install the unit as `/etc/systemd/system/ozma-delivery.service`, then validate and enable it using the normal host change process:

```sh
systemd-analyze verify /etc/systemd/system/ozma-delivery.service
systemctl daemon-reload
systemctl enable --now ozma-delivery.service
```

The command line intentionally contains no credentials. Do not add secrets to `ExecStart`; use an appropriately protected, supported secret-delivery mechanism if one becomes necessary.

## Bootstrap, admission, and policy

Initialize the host explicitly as the service account, before serving, using the SDK's supported `init` operation and the host path `/var/lib/ozma-delivery/host`. Initialization is an operator action, not an implicit service startup side effect. The init flow already includes the `notes` bundle; do not separately assume notes are omitted. Bundle/admit the required `notes` and `draw` capabilities/content according to the SDK's documented validation and admission workflow before use. Review what is being admitted and retain the resulting audit/state evidence.

Set projection policy deliberately with the SDK command form:

```text
projection-policy ROOT --user alice [--edit] [--control]
```

Replace `ROOT` with the intended projection root. `--edit` and `--control` grant additional powers: omit them unless specifically approved. Use the SDK version's `--help` and policy documentation to perform the command; this unit does not embed policy or user credentials.

## Rotation, backups, and recovery

Rotate service credentials/keys and any external TLS certificates under the relevant issuer and SDK procedures; never place credentials in unit arguments or logs. Plan rotation with affected clients, revoke old material, and verify the new policy and service behavior.

Back up the SQLite database using SQLite's supported online backup mechanism (for example, the SQLite backup API/CLI), with a consistent snapshot and protected destination. **Do not copy a live SQLite database file as a hot backup**; WAL/journal state can make that copy incomplete. Protect backups at least as strictly as the state directory and test restore procedures periodically.

For restore, drain/stop service traffic first, preserve the pre-restore state, restore a verified backup while the service is stopped, and check ownership/modes and database integrity before restart. Treat restored state as trusted only after validating its provenance and integrity and reviewing authorization/admission state; a backup restore can roll back revocations and policy. Reconcile trust and rotate/revoke credentials as needed before reopening access. If safe validation is unavailable, keep the service drained and use a read-only fallback/maintenance mode rather than accepting writes. Re-enable traffic only after an operator has verified the restored service and its TLS/authentication boundary.
