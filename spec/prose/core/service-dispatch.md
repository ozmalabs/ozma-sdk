# Service dispatch — draft 1

Service dispatch covers two things on a host: the services its own service
manager runs (systemd, launchd, the Windows Service Control Manager and
similar), and how a request for a service becomes a running instance. The
[schema](../../schemas/core/service-dispatch-v1.schema.json) is registered as
`org.ozma.service-dispatch/1`. Times are Unix milliseconds.

## Native units

A `unit` is one service-manager definition, such as a systemd `.socket` or
`.service` file. `native` names its round-trip profile and the document that
holds the definition. Ozma adopts a unit by holding that document unchanged;
the record carries only what Ozma manages and observes:

- `desired.enablement` (`enabled`, `disabled`, `masked`, `static`, `manual`) and
  `desired.run` (`started`, `stopped`, `unchanged`). `unchanged` leaves the
  run state to the host.
- `observed` is a dated report from a named source. It is not desired state and
  may be absent or stale.
- A `user`-scope unit names its owning account; a `system` unit does not.

Changing desired state is a management action. It needs an authorized request
under [Control](control.md); reading the document does not start, stop or
enable anything. Ozma must not rewrite a native definition it cannot round
trip. The `systemd-unit/1` reference reader maps `[Unit]`, `[Socket]`,
`[Service]` and `[Install]` keys it understands and refuses any other key,
section, line continuation, repeated `ExecStart=` (including resets), or `%`
specifier rather than ignoring it.
Drop-ins and generated units are separate documents and are not merged.

## Dispatch

- **Template.** A versioned recipe: the service contract it provides, its
  provider, how instances are keyed (`per-connection`, `per-invocation`,
  `per-session`, `per-principal`, `singleton`), the resources each instance
  needs, and optional limits.
- **Dispatcher.** What starts instances of a template: a socket listener
  (systemd `Accept=yes`/`Accept=no`, inetd `nowait`/`wait`) or an Ozma
  invocation. `owner: host` means the host's service manager owns the listener
  and `unit` names its definition. `owner: ozma` means Ozma owns it.
- **Instance.** One running or retired process for one key.
- **Lease.** A claim on a resource. An exclusive lease has at most one holder,
  and its `scope` is the ID of the instance it belongs to, even while warm and
  unheld. A shared lease's `scope` identifies one `shareWithin` domain: a
  session, a principal or a mesh. Session and principal domains use the full
  `{mesh, id}` reference; mesh domains use a mesh ID string. Migrate old draft
  session/principal strings using authoritative scope evidence; reject ambiguous
  or unqualified strings, including for an unheld lease. There is one shared lease per resource and
  domain value. Every holder must fall inside that domain according to its
  admitted decisions, so a host-native instance, which has none, can share only
  within the explicitly declared `hostMesh`. An empty lease stays warm for
  reuse. A running instance
  binds each template resource exactly once. `reused` is the provider's report
  that the binding attached to an existing warm lease. It is informative and is
  not checked.

## Admission

`admission` states who decided before an instance started:

| Value | Meaning |
|---|---|
| `ozma` | An Ozma decision admitted each instance. `admitted` lists the principal, session and decision. |
| `host-native` | The host's own checks (for example sshd authentication) ran. Ozma admitted nothing, and `admitted` is empty. |
| `none` | Nothing checks before start. |

A host-owned dispatcher is never `ozma`-admitted and cannot report a
`mesh-principal` peer, because Ozma does not see the connection before the host
does. Exposure to the mesh or a scope requires Ozma admission, and therefore an
Ozma-owned listener. A `mesh-principal` peer identity requires the same.

## Reference checks

`tools/service_dispatch.py` checks what the schema cannot: references resolve;
a `per-connection` template is reached only through a per-connection socket;
`admitted` matches the dispatcher's admission; running instances have unique
keys and stay within `singleton` and `maxInstances`; running instances bind
every template resource once; every binding has a lease it holds and every
lease holder is a running instance bound to it; exclusive leases have one
holder scoped to it; shared leases are unique per domain and hold only
instances inside it. The
[conformance suite](../../../conformance/suites/core/test_service_dispatch.py)
exercises these, and the shared [round-trip suite](../../../conformance/roundtrip/README.md)
covers `service-dispatch/1` and `systemd-unit/1`. No live service manager has
been qualified.
