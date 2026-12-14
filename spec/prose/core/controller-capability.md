# Controller capabilities — draft 1, revision 2

A controller capability is one separately packaged part of the Ozma
controller: audio, media, a terminal service and so on. The controller core
owns identity, auth, the node registry, focus, the event bus, the HTTP edge
and the capability host. Everything else is a capability with a signed
manifest, its own lifecycle and a versioned contract with the core. A
capability may be written in Rust or Python behind the same contract.

Two schemas encode the boundary:

- The [manifest schema](../../schemas/core/controller-capability-v1.schema.json),
  registered as `org.ozma.controller-capability/1`, describes one capability.
- The [wire schema](../../schemas/core/capability-wire-v1.schema.json),
  registered as `org.ozma.capability-wire/1`, describes one frame between the
  core and a capability process.

They are separate identifiers because they change separately. A manifest is a
signed document; changing its shape means re-signing every manifest. The wire
is negotiated per connection through the contract ABI in `hello`. Field names
are snake_case to match the `ozma-component` manifest and the OzmaOS broker
envelope that this contract extends. Times are milliseconds.

Revision 2 replaces route prefixes with path templates and adds
unauthenticated routes, the scope hierarchy, one naming grammar, wildcard
subscriptions, per-method requirements and network leases. The changes are
listed under [Revision 2](#revision-2).

## Manifest

The document has three fields: `schema`, `manifest` and `signatures`. The
`manifest` object extends the `ozma-component` manifest:

| Field | Meaning |
|---|---|
| `id` | Capability ID, `^[a-z0-9][a-z0-9._-]{0,63}$`, as for components. |
| `version` | Semantic version of this build. |
| `contract` | Capability contract ABI `{major, minor}` the capability was built against. It replaces the component `core_abi` and core version bounds. |
| `implementation` | `rust-inproc` (linked into the core, or a third-party `cdylib`), `rust-process` or `python-process`. |
| `origin` | `{"kind": "in-tree"}` or `{"kind": "third-party", "publisher": ...}`. Whether a publisher is verified is local policy, not manifest data. |
| `entrypoint` | Crate registration, executable or Python `module:callable`. |
| `artifact_sha256` | Digest of the package bytes. Required for third-party capabilities. |
| `worker_group` | Python only. Capabilities in one group share a worker process; each is still a separate capability with its own connection and generation. |
| `provides` | Service contracts it implements, each `{contract, major, minor}`. |
| `requires` | Contracts it calls, each `{contract, major, min_minor}` with optional `methods`. |
| `routes` | HTTP and WebSocket routes it serves, as path templates. |
| `events` | Topics it publishes and subscribes to; subscriptions may end in a wildcard. |
| `resources` | Lease requests, including outbound network access. |
| `dispatch` | Service-dispatch template reference. |
| `lifecycle` | Optional `health_timeout_ms` (default 5000) and `drain_timeout_ms` (default 30000). |

### Signatures

`signatures` is a list of one to eight independent signatures, each
`{algorithm, key_id, signature}`, with the signature bytes in lowercase
hexadecimal. `algorithm` is an ID from the algorithm registry
`org.ozma.crypto-suite/1`, for example `ml-dsa-65`, `ml-dsa-87`, `ed25519`, or
the composite `ml-dsa-65+ed25519`. The manifest does not fix an algorithm, and
a pair `(algorithm, key_id)` appears at most once. In-tree manifests are
signed too, so the host has one admission path.

Each signature covers: the ASCII domain `ozma-controller-capability-v1`, a
zero byte, the algorithm ID and then the key ID, each preceded by its length as
a 4-byte big-endian integer, then the canonical JSON of the `manifest` object.
Because the algorithm ID is signed, a signature cannot be relabelled as another
algorithm. A signature covers only the manifest, so signatures can be added or
removed without invalidating the others; policy, not the signature set,
decides what is enough. This layout follows the `ozma-component` v2 message
with the suite byte replaced by the algorithm ID. Canonical JSON is RFC 8785:
sorted keys, no whitespace, UTF-8. Manifests hold only strings, integers,
booleans, arrays and objects, so key order is the only thing that varies
between encoders.

Which signatures are enough comes from the verifier's crypto policy, not from
the manifest. A policy lists the `allowed` algorithm IDs and one rule:

| Rule | Met when |
|---|---|
| `any` | At least one signature counts. |
| `threshold`, `count` | Signatures from at least `count` distinct keys count. |
| `all-of`, `algorithms` | A signature counts for every listed algorithm (hybrid). |

A signature counts when its algorithm is allowed, its key is in the trust
store for that same algorithm, and it verifies. Signatures that do not count
are ignored, so a manifest may carry an old key's signature during rotation.
An algorithm ID the verifier does not know rejects the manifest. The default
policy allows only `ml-dsa-65` with rule `any`.

A hybrid policy is how a verifier refuses downgrade. Under
`all-of ["ml-dsa-65", "ed25519"]`, a manifest whose ML-DSA-65 signature was
stripped fails. Under a policy that allows only `ml-dsa-65+ed25519`, the
classical half of a composite presented on its own fails, because the key is
trusted only for the composite. A composite's public key and signature are its
parts concatenated in ID order, each part verified over the same message.
This encoding is an assumption until `org.ozma.crypto-suite/1` defines it.

The host checks the signatures against its policy and trust store before it
acts on any other field, and treats the publisher as local policy input. A
valid signature authenticates the manifest. It does not sandbox the
capability.

### Names

Contract names, topic names and RPC method names share one grammar. A name is
a sequence of segments joined by `.`; a segment is `[a-z0-9][a-z0-9_-]*`, so
both `_` and `-` are allowed and a segment is never empty. A contract or topic
name has at least two segments and at most 128 characters, for example
`org.ozma.controller.audio` or `org.ozma.controller.core.node.token_changed`.
A method name has one or more segments and at most 128 characters, for
example `set_volume` or `focus.activate`. Names are compared byte for byte;
`a_b` and `a-b` are different names. A subscription may add a final `.*`
(see [Events](#events)); nothing else may contain `*`.

Names that already match this grammar are used unchanged, so no rename is
lossy. By convention:

- a capability provides `org.ozma.controller.<capability>` and the core
  provides `org.ozma.controller.core`;
- a topic is the name of a contract its publisher provides followed by the
  topic's own segments, so the core's topics are under
  `org.ozma.controller.core.` and cannot collide with a capability's;
- a method is the plan or legacy name, lowercased, dots kept:
  `focus.activate`, `nodes.list`.

The convention is not checked; one publisher per topic and one provider per
contract are.

### Contracts

A contract is versioned by major and minor. A requirement
`{contract, major, min_minor}` is met by the one provider of that contract and
major whose minor is at least `min_minor`. The core provides its own
contracts, such as `org.ozma.controller.core`. In a loaded set:

- each contract major has exactly one provider, the core or one capability;
- every requirement resolves;
- the graph from each capability to the providers it requires is acyclic;
- a capability does not require a contract it provides.

The core loads capabilities dependency-first and keeps a reference count of
dependents, as `ComponentManager` and `ozma-component` do. A capability with
dependents cannot be unregistered. An update is admitted only if the set with
the new manifest in place of the old one still meets these rules, so an update
cannot drop a minor that a dependent requires.

A requirement may list `methods`, the methods of that contract the
capability calls. The core then answers a call to any other method of the
contract with `denied`, before dispatch. A requirement without `methods`
allows every method of the contract; both forms are valid and may be mixed
in one manifest. Topics are not listed here: `events` already declares each
topic.

### Routes and scopes

Each route is `{id, path, methods, kind}` with a `scope`, or with
`auth: none` and no scope, and optional `auth` (default `required`),
`timeout_ms` (default 30000) and `max_body_bytes`. `kind` is `http`
or `websocket`; a WebSocket route lists only `GET`.

**Templates.** `path` is a template of segments separated by `/`:

- static text of `[A-Za-z0-9._~-]`, which matches the same raw segment;
- `{name}`, which matches any one non-empty raw segment;
- `{name:path}`, only as the last segment, which matches one or more
  non-empty raw segments (the rest of the path), for proxies and file trees.

Parameter names are `[a-z_][a-z0-9_]*` and unique within a template. A
template matches a path exactly: it has no trailing slash and does not match
longer paths, so `/api/v1/audio` matches neither `/api/v1/audio/volume` nor
`/api/v1/audio/`. Matching uses the raw, still percent-encoded path, and
parameter values are raw: `{item}` against `/api/v1/media/items/a%2Fb` is
`a%2Fb`. The query string is not part of the match.

**Precedence.** Among the routes whose template matches the path and that list
the method, the core dispatches to the one of highest precedence. Two
templates are compared segment by segment from the left; at the first segment
where they differ, a static segment beats a parameter and a parameter beats a
tail. `/api/v1/users/me` therefore beats `/api/v1/users/{user_id}` for
`/api/v1/users/me`, and `/api/v1/media/files/index` beats
`/api/v1/media/files/{file_path:path}`. A path that some template matches but
no route for that method answers 405; a path no template matches answers 404.

**Conflicts.** Two templates have the same shape when they are equal after
dropping parameter names. Precedence orders any two templates of different
shapes that match a common path, so two routes conflict exactly when their
templates have the same shape and their method sets share a method. Routes
that conflict cannot be loaded together, whether they belong to one
capability, two capabilities, or a capability and the core. Ownership is per
template: the core may own `/api/v1/nodes/{node_id}` while audio owns
`/api/v1/nodes/{node_id}/audio`, and two capabilities may own the same
template with different methods.

The core states its own routes as a list of `reserved_routes`, each
`{path, methods}` with an optional `id`; without `methods` an entry reserves
every method. The list is explicit; there are no reserved prefixes. The same
conflict rule applies against it, with one addition: a core route ending in a
tail reserves its whole subtree for its methods, so a capability template that
can match any path the tail matches conflicts with it even where it would win
on precedence. The core's own routes must not conflict with each other.

**Scopes.** `scope` is `read`, `write` or `admin`, the lowest scope the
caller needs, and is required unless `auth` is `none`. The scopes are ordered:
`admin` includes `write`, which includes `read`. The core sends, in
`context.scopes`, the scopes granted to the principal, not an expanded set;
a route's scope is met when any granted scope is the route's or a higher one.
An admin caller is allowed on a read route even though `read` is not in its
list. The core checks this before it forwards a request, and the capability
checks it again the same way. The scope tables that live in controller code
today become manifest data.

**Unauthenticated routes.** `auth` is `required` (the default) or `none`. A
route with `auth: none` has no `scope`. The core forwards requests on it
without authenticating them: it does not answer 401, it still removes
credential headers, and the forwarded `context` is empty, with no principal,
scopes or session. A capability may declare such routes only where local
policy lets that capability expose unauthenticated routes, and an
unauthenticated write route must also be listed by its route ID. A write
route is a WebSocket route or one that lists a method other than `GET`,
`HEAD` and `OPTIONS`. The core checks the policy when it admits a set or an
update; a manifest that breaks it is not loaded. A policy has the form:

```json
{"unauthenticated": {"media": {"write_routes": ["pair"]}, "identity-services": {}}}
```

Here `media` may expose unauthenticated read routes and the write route
`pair`, `identity-services` only read routes, and every other capability none.
The default policy is empty.

For receipts, an unauthenticated route counts as a write route or a read
route by the rule above.

### Events

`events.publish` and `events.subscribe` list topics as `{topic, major}`. Each
topic major has one publisher, the core or one capability. Every exact
subscription must have a publisher in the loaded set.

A subscription, never a publication, may end in `.*` after at least two name
segments: `org.ozma.controller.observability.alert.*` matches every topic of
the same major with one or more further segments, such as
`org.ozma.controller.observability.alert.raised`, but not
`org.ozma.controller.observability.alert` itself. A wildcard is a pattern and
need not match a loaded topic. Delivery always names the concrete topic, and
a subscriber whose exact and wildcard subscriptions both match a topic
receives each event once. The callbacks wired by hand between
controller modules today become declared topics or `rpc` calls.

### Resources and dispatch

`resources` are lease requests in the terms of
[service dispatch](service-dispatch.md): `{id, kind, name, use, access}`, with
`share_within` exactly when `use` is `shared`. `kind` is `device`, `port`,
`storage`, `secret`, `setting` or `network`, and `name` says which one. A
secret lease yields a scoped handle from the core's key store, not key
material.

A `network` lease declares outbound connections the capability makes. It
carries `egress`, either a destination `{protocol, host, port}` with
`protocol` `tcp`, `udp`, `http` or `https` and `host` a lowercase DNS name,
IPv4 address or bracketed IPv6 address, or `{profile}`, a named egress
profile that local policy defines for destinations known only at run time
(for example the peer controllers a grid health loop polls). `access` is
`read-write`; `name` labels the use. Whether the destination is enforced
depends on the host: under OzmaOS the provider applies it, and a conventional
host may only be able to review it. Listening ports stay `port` leases.

`dispatch` names a template in an `org.ozma.service-dispatch/1` document by
`{id, revision}` and states its `instance_key`: `singleton` for most
capabilities, `per-session` for terminal, remote desktop and similar. The
template's `instanceKey` must be the same and its resources must be the
manifest's lease requests with the same IDs, use, sharing domain and access.
On OzmaOS this template is the record `ozmad` consumes; elsewhere the core's
own workload backend reads it.

## Lifecycle

A capability generation moves through `register`, `health`, `serve`, `drain`
and `unregister`. The core assigns generations; they increase and are never
reused.

1. **Register.** The core verifies the manifest, checks the set rules above,
   grants leases and starts the generation. A process capability connects and
   sends `hello`.
2. **Health.** The core sends `lifecycle` `health` and waits up to
   `health_timeout_ms`. A healthy reply is `{"healthy": true}`; anything else
   is a fault.
3. **Serve.** The core sends `serve` and adds the routes, topics and provided
   contracts to its tables. Only now does traffic flow.
4. **Drain.** The core removes the generation from its tables and sends
   `drain`. In-flight requests may complete until `drain_timeout_ms` passes.
5. **Unregister.** The core sends `unregister`, releases leases and revokes
   the generation's launch handle and connection.

A hot update stages generation N+1 through register and health while N keeps
serving. If N+1 fails either step, the core unregisters it and N keeps serving
(rollback). If it passes, the core swaps the route table to N+1 in one step,
then drains and unregisters N. Returning to an older version is another
update with a new generation number.

**Phase order.** On the capability end a connection starts `bound` after
`hello`. A `lifecycle` frame is accepted only in these states:

| Phase | Accepted while | State after |
|---|---|---|
| `register` | `bound` | `registered` |
| `health` | `registered`, `serving`, `draining` | unchanged |
| `serve` | `registered` | `serving` |
| `drain` | `registered`, `serving` | `draining` |
| `unregister` | `bound`, `registered`, `serving`, `draining` | `unregistered` |

A `lifecycle` frame whose `generation` is not the one the connection is bound
to, or whose phase is not accepted in the current state, gets `conflict`. A
retry of an earlier lifecycle request with the same request ID and digest
replays its receipt instead (see receipts below), so a lost reply does not
turn into `conflict`. New `http`, `rpc` and `event` requests that arrive while
the capability is not `serving` get `unavailable`, and no receipt is kept for
them, so a retry after `serve` runs. Stream frames of exchanges already in
flight continue while `draining`.

**Drain timing.** The capability answers `drain` when its in-flight requests
have finished, or after `min(drain_timeout_ms, timeout_ms) − margin`
milliseconds, whichever is first. `timeout_ms` is the `drain` frame's own; the
margin is the time the capability keeps back to write its reply (the
reference uses 50 ms). Requests still in flight at that point are fenced: the
capability cancels their work and sends no reply for them, and their receipts
follow the cancellation rules below. The core sends `drain` with a
`timeout_ms` of at least `drain_timeout_ms` plus that margin. When the drain
reply arrives, or the drain deadline passes without one, every request the
core still has outstanding on that generation resolves as `uncertain`.

**Generation fencing.** Each request is bound to the generation it was
dispatched to. A reply is accepted only from that generation, on that
generation's connection. When a draining generation answers `drain` or passes
its deadline, its outstanding requests resolve as `uncertain`, and any later
reply from it is discarded. The core never re-sends a request with side
effects to the new generation on its own; a client retry with the same request
ID reaches it through the receipt rules below.

## Wire

Rust capabilities linked into the core exchange the same values through Rust
types without framing. The core still applies scopes, generations, receipts
and the fault mapping to them.

Process capabilities connect to a Unix socket owned by the core (a named pipe
on Windows), readable only by the core's account and the worker accounts it
launched. The core authenticates the peer by its operating-system credentials
first, then by the launch handle in `hello`. A launch handle is bound to one
capability and generation and never appears on a command line.

**Launch delivery.** On a conventional host the core's workload backend
starts the worker with two environment variables: `OZMA_CAPABILITY_SOCKET`,
the socket path (pipe name on Windows), and `OZMA_CAPABILITY_LAUNCH_HANDLE`,
the handle. The worker reads both and removes both from its environment before
it runs capability code or starts a child process, so neither is inherited.
A worker started without them fails to start. Under OzmaOS, `ozmad` hands the
worker its socket and handle; how it does so is provider-defined and outside
this contract.

### Frames

A frame is a 4-byte big-endian length followed by that many bytes of UTF-8
JSON holding one object. The length is 1 to 65536 (64 KiB), the same bound as
the OzmaOS broker. Duplicate object keys are rejected at every depth, and so
are `NaN`, `Infinity` and invalid UTF-8.

A receiver closes the connection, without a reply, when a frame's length is
out of bounds, its bytes are not strict JSON, or it is not an envelope: unknown
or missing envelope fields, an unknown operation, or a `result` that is not
exactly one of `Ok` and `Err`. A sender never writes a frame over 64 KiB; it
streams a large body or answers `resource_exhausted`.

### Envelope

A request is the broker request:

```json
{"protocol_version": 1, "request_id": "rpc-1", "operation": "rpc", "payload": {}}
```

A response is the broker response, with serde's encoding of a Rust `Result`:

```json
{"protocol_version": 1, "request_id": "rpc-1", "result": {"Ok": {}}}
{"protocol_version": 1, "request_id": "rpc-1", "result": {"Err": "denied"}}
```

`protocol_version` is 1. `request_id` is 1 to 128 bytes of
`[A-Za-z0-9._-]`. A request whose `request_id` breaks that rule is discarded
without a reply and is not run: a reply would have to echo the ID, and a
response with an invalid ID is not a valid frame. The sender resolves it as
`uncertain` at its deadline. Before `hello` has been answered such a frame
closes the connection like any other non-`hello` frame. A request with a valid
ID but a bad version, or a payload that does not match its operation, gets
`{"Err": "invalid_request"}`.

One connection carries many requests in both directions at once. Request IDs
are unique per sender:

- The core never reuses a request ID it has sent to a capability, across all
  generations and connections of that capability, except to retry the same
  request.
- A capability never reuses a request ID within `receipt_ttl_ms`, across its
  connections, except to retry the same request.

A response that matches no outstanding request is discarded; it is usually a
reply that arrived after its deadline. A response that matches an outstanding
request but is invalid fails that request with `backend_unavailable`.

`operation` names the message kind:

| Operation | Sent by | Purpose |
|---|---|---|
| `hello` | capability | First frame. Contract ABI negotiation and launch-handle binding. |
| `http` | core | A request forwarded from the edge. |
| `stream` | both | Body chunks and WebSocket messages of an open `http` exchange. |
| `rpc` | both | A call to a contract. The core routes calls between capabilities. |
| `event` | both | Publishing (capability to core) or delivery (core to subscriber). |
| `lifecycle` | core | `register`, `health`, `serve`, `drain`, `unregister`. |

A frame of a kind its sender may not send gets `invalid_request`. Any frame
other than `hello` before negotiation closes the connection, and a second
`hello` gets `invalid_request`.

### hello

The capability sends `{"contract": {"major", "minor"}, "launch_handle": ...}`.
The core refuses an unknown or revoked handle with `denied`. It answers
`unsupported` if the major differs from its own or the minor is newer than its
own: a capability built against a newer minor may depend on features the core
lacks. Otherwise it replies with the negotiated contract (the capability's
minor), the capability ID and generation bound to the handle,
`max_frame_bytes` (65536), `receipt_ttl_ms` and `stream_window`. Identity
comes from the handle, never from a claim in the payload.

Draft 1 defines contract ABI 1.0. A core or SDK that implements this draft
serves and offers 1.0. The vectors use a core at 1.1 only to exercise
negotiation; no minor 1 feature is defined.

### http and stream

An `http` payload carries `route` (the route ID the core matched), `method`,
`path`, `query`, `headers` as ordered `[name, value]` pairs with lowercase
names, `timeout_ms` and the core's `context`. `path` is the raw path as the
edge received it: still percent-encoded and not normalised. Route templates
match it segment by segment without decoding, so `%2F` stays inside a segment.
A capability adapter that needs a decoded path decodes it; an ASGI adapter
sets `path` to the decoded form and `raw_path` to the forwarded bytes. A body
of up to 32 KiB travels inline as `body_b64`. A larger body sets
`streamed: true` instead and follows as `stream` frames. The core removes
`authorization`, `cookie` and `proxy-authorization` headers before
forwarding. The edge itself answers 401 for missing credentials on a route
that requires authentication, 404 for no route, 405 for a method no matching
route lists and 413 for a declared `content-length` over `max_body_bytes`,
all before dispatch.

`context` is empty on an `auth: none` route. On any other route it holds the
principal and the scopes granted to it; `scopes` appears exactly when
`principal` does, and `session` only with a principal.

The capability end rechecks a forwarded request before it runs it: a route it
does not serve, or a `path` the route's template does not match, gets
`not_found`; a method the route does not list gets `invalid_request`; on an
`auth: none` route, a context with a principal or scopes gets
`invalid_request`; on any other route, a context without a principal, or
whose granted scopes do not meet the route's scope, gets `denied`.

**Body limit.** A streamed body with no declared length may pass
`max_body_bytes` only as it arrives. The core counts what it forwards; after
the frame that takes the total past the limit it forwards no more body and
ends the stream with `close` and `close_code` 1009. The capability, which
counts too, answers with an HTTP 413 response in an `Ok` result, for example
`{"Ok": {"status": 413, "headers": [...], "body_b64": ...}}`, and acknowledges
and drops any body frames that still arrive. This is an HTTP status, not a
fault: `resource_exhausted` maps to 429 and is not used for it.

The `Ok` result is `{status, headers}` with either `body_b64` or
`streamed: true`. `status` is 101 or 200 to 599; other 1xx are not final
responses.

**WebSocket.** A forwarded request on a `websocket` route is an upgrade. The
capability accepts with `{"Ok": {"status": 101, "headers": [...]}}`, which has
neither `body_b64` nor `streamed`. `headers` may carry
`sec-websocket-protocol` with the chosen subprotocol and extension or
application headers; the edge produces the upgrade itself, including
`sec-websocket-accept`. Any other status refuses the upgrade and is an ordinary
HTTP response. A 101 on a route that is not a `websocket` route, or a 101 with
a body, is an invalid response and fails the request with
`backend_unavailable`. After a 101 both sides exchange `stream` frames.

One WebSocket message is one `text` or `binary` chunk of at most 32 KiB. There
is no fragmentation across frames. A side that has to forward a larger message
(the edge from its client, the capability from its application) closes the
socket with `close_code` 1009 instead.

A WebSocket upgrade keeps no receipt, whatever the route's scope: a retried
upgrade opens a new socket. So the upgrade itself must have no effect beyond
opening the socket. Effects happen only in response to messages, which have no
request IDs and no replay; a WebSocket application protocol that needs
at-most-once effects carries its own message IDs, or performs the effect
through an `http` write route or an `rpc`.

A `stream` frame is `{stream, seq, chunk}`. `stream` is the request ID of the
`http` exchange. `seq` starts at 0 for each direction and increases by one; a
gap or repeat gets `invalid_request`, and a chunk for an unknown or closed
stream gets `not_found`. `chunk` is `data` (HTTP body bytes), `text` or
`binary` (WebSocket messages), each with `data_b64`, or `close`, which ends
that direction. On a WebSocket, `close` may carry the `close_code`. On an HTTP
body, `close` without a code ends a complete body, 1011 marks an aborted body
and 1009 a body the core stopped forwarding at `max_body_bytes`. The edge
handles WebSocket ping and pong itself.

**Acknowledgement.** The receiver acknowledges each `stream` frame with
`{"Ok": {}}` when it has consumed it: handed it to the application or the
client connection, or dropped it under a rule above. Reading it off the socket
is not enough, so the acknowledgements carry backpressure. A sender keeps at
most `stream_window` unacknowledged frames per stream. A frame that arrives
while `stream_window` frames of its stream are unacknowledged gets
`resource_exhausted`. A `close` chunk is exempt and may exceed a full window by
one, so a stalled stream can still be ended.

A frame must be acknowledged within its route's `timeout_ms` (default 30000)
of being sent. When that passes, the sender abandons the stream: it sends no
more `data`, `text` or `binary` chunks, sends `close` with 1011, and treats the
exchange's outcome as `uncertain`. The core then ends the client side: it
aborts an HTTP response or closes a WebSocket with 1011.

### rpc

A capability calls a contract with `{contract, major, method, args,
timeout_ms}`. The core checks that the contract is in the caller's
`requires`, and, if that requirement lists `methods`, that the method is one
of them (otherwise `denied`). It then resolves the provider and forwards the call
with a `context` naming the caller capability and generation. A provider that
is not `serving` (registered but not yet serving, draining, or not loaded)
gets the call answered `unavailable` by the core, before dispatch and without
a receipt, so a retry after the provider serves runs. A capability answers a
contract it does not provide, or a method it does not implement, with
`unsupported`.

Capabilities never connect to each other; every call goes through the core so
that scope, lease and generation checks apply.

A call made while handling a request may set `on_behalf_of` to that request's
ID. The core decides. It accepts an `http` or `rpc` request whose context
carries a principal, that it has in flight to the caller on the caller's
current generation, and then copies that request's principal, granted scopes
and session into the forwarded context. Anything else (an `event`, an `http`
request on an `auth: none` route, an `rpc` without a principal, a request
already answered or fenced, another generation) gets `denied`. A capability SDK may check the same rule before
sending, but the core's check is the one that counts.

### event

A capability publishes `{topic, major, data}` for a topic it declared in
`events.publish`; a publish on another topic gets `denied`. The core delivers
it to each subscriber with a `context` naming the publisher and a
per-subscriber `seq`. A subscriber that receives a delivery for a topic that
matches none of its `events.subscribe` entries, exactly or through a
wildcard, answers `not_found`. A `topic` in an `event` frame is always
concrete; a wildcard there is `invalid_request`. Delivery is ordered per
publisher and topic. Each subscriber has a bounded queue; when it overflows
the core drops the oldest events and sets `dropped` on the next delivery to
the number lost.

An `event` may carry `timeout_ms`, the time the sender waits for the
acknowledgement. Without it the deadline is 5000 ms. The core sets it on every
delivery.

### Deadlines and retries

`http`, `rpc` and `lifecycle` requests carry `timeout_ms`, the time the
sender will wait; `event` requests carry it or default to 5000 ms. A sender
with no reply by then resolves the request as `uncertain`. A receiver aims to
reply before the deadline less a margin and sends nothing once the deadline
has passed, since the sender has stopped waiting. When a connection closes,
every request outstanding on it is `uncertain`, and its streams end.

A lost reply is not evidence that a request failed. The receiver keeps a
receipt for each `rpc`, `event`, `lifecycle` and write- or admin-scope `http`
request (for an `auth: none` route, a write route as defined above), keyed by
request ID. WebSocket upgrades keep none (see above). The
receipt holds the SHA-256 of the canonical JSON of `{operation, payload}`
without `timeout_ms`. A retry with the same request ID and the same digest
gets the original result without running again; key order and a shorter
remaining timeout do not change the digest. The same request ID with a
different digest gets `conflict`. A retry that arrives while the first
execution is still running waits for its result, within its own deadline.
Read-scope `http` requests may run again. Senders do not reuse a request ID
after `receipt_ttl_ms`.

**Receipt scope.** Lifecycle receipts belong to one connection, which is one
generation; they end with it. `rpc`, `event` and `http` receipts belong to
the capability instance (the dispatch instance: the capability for
`singleton`, one session's instance for `per-session`) and are shared by all
of its connections, so a retry that reaches the instance over a new connection
is replayed. The core keeps the receipts of requests it receives from a
capability the same way, keyed by capability instance. A capability whose
receipts must survive a restart or an update keeps them in its own state and
documents that boundary.

**Work past its deadline.** A receiver may stop work that cannot finish in
time, and the receipt follows what happened:

- Work stopped before it started any effect keeps no receipt. A retry runs it.
- Work that completes, even after the deadline, records its result, and the
  receipt lasts `receipt_ttl_ms` from completion. No reply is sent past the
  deadline, but a retry gets the committed result. This covers a timeout after
  commit followed by an exact retry.
- Work stopped after an effect may have started records `{"Err":
  "uncertain"}`. A retry gets `uncertain` and does not run again; the caller
  reconciles by reading state.

A receiver that cannot tell whether an effect started (for example, a Python
task cancelled at an arbitrary await) treats it as started, or lets the work
run to completion. Fencing at `drain`, `unregister` or connection loss follows
the same rules.

**Streamed exchanges.** For a request with `streamed: true` the digest covers
the `http` payload, headers included, but not the body bytes that follow; the
receipt is looked up before the body arrives. A write route that needs the
body bound to the request ID needs an inline body, or a client digest header
such as `content-digest` (RFC 9530), which the digest covers as a header. A
receipt whose result is a streamed response cannot replay the body, so a retry
gets `{"Err": "uncertain"}`: it learns that the request ran, not its output.
Body frames of a request answered from a receipt, or already answered, are
acknowledged with `{"Ok": {}}` and dropped until the `close` chunk; after
that, frames get `not_found`.

## Faults

Faults are the broker's values. The core maps them to HTTP once, at the edge,
and nowhere else. The error body is `{"detail": "<fault>"}`.

| Fault | Meaning | HTTP |
|---|---|---|
| `invalid_request` | Malformed request, wrong payload, wrong method for a route. | 400 |
| `denied` | Caller lacks the scope, grant, declaration or handle; or supplied authority itself. | 403 |
| `not_found` | Unknown object, route, stream or subscribed topic. | 404 |
| `conflict` | State or revision conflict; request ID reused with a changed body; lifecycle frame for another generation or out of order. | 409 |
| `resource_exhausted` | A bound or quota was reached, including a full stream window. Not a body over `max_body_bytes`, which is HTTP 413. | 429 |
| `unsupported` | Contract major or minor, method or feature not supported. | 501 |
| `backend_unavailable` | A dependency or handler failed, or the capability answered with an invalid response. | 502 |
| `unavailable` | Not serving now: not registered, not yet serving, draining, unhealthy, or a lifecycle handler failed. | 503 |
| `uncertain` | Outcome unknown: deadline passed, connection lost, generation drained, or a replayed streamed response. | 504 |

A request with an invalid `request_id` gets no fault at all; it is discarded.

A capability may still return any HTTP status in an `Ok` `http` result, for
example 404 for a missing item or 413 for a body over its limit. Faults are
for failures of the exchange.

**Handler errors.** When a capability's handler fails with an error that is
not a fault, the capability answers `backend_unavailable` for `rpc` and
`event`, `unavailable` for `lifecycle`, and an `Ok` result with status 500 for
`http`. If the `http` handler had already sent its status, the capability
ends the stream instead: `close` with 1011 on an HTTP body or a WebSocket.
The result is recorded in the receipt like any other.

## Authority

Authority comes only from the core. The core sets `context` on `http`, `rpc`
and `event` frames it sends: the principal (`user`, `node` or `service`), its
granted scopes and session for `http` (nothing on an `auth: none` route); the
caller for `rpc`; the publisher for
`event`. A frame from a capability that carries `context` is refused with
`denied`, and so is a call to a contract the capability did not declare in
`requires` and a publish on a topic it did not declare in `events.publish`.
Identity on a connection comes from peer credentials and the launch handle,
not from `hello` fields. After `unregister` the generation's launch handle is
revoked and its connection closed; a `hello` with that handle gets `denied`.

Media never crosses this socket. Audio, video and HID streams stay on
`ozma-transport` between nodes and clients; a capability uses the socket only
to control them.

## Revision 2

Revision 2 changes draft 1 as follows. Contract ABI stays 1.0 and the
schema identifiers do not change; draft documents are not compatible across
the revision.

| Area | Draft 1 | Revision 2 |
|---|---|---|
| Route field | `prefix`, matching longer paths | `path`, a template matched exactly; `{name:path}` tail |
| Route choice | Most segments wins | Static beats parameter beats tail, among routes listing the method |
| Overlap | Any overlap between owners rejected | Conflict only for the same shape and a shared method; nested ownership allowed |
| Core table | `reserved_prefixes` | `reserved_routes` `{path, methods?, id?}`; a core tail reserves its subtree |
| Authentication | Every route needs `scope` | `auth: none` routes, admitted by local policy, empty context |
| Scopes | Exact membership | `admin` ⊇ `write` ⊇ `read`; the core sends the granted set |
| Names | Methods `[a-z][a-z0-9_]*`; contract and topic segments without `_` | One grammar, segments `[a-z0-9][a-z0-9_-]*`, dots in methods |
| Subscriptions | Exact | Trailing `.*` wildcard; publish stays exact |
| `requires` | Per contract | Optional `methods`; the core denies other methods |
| Leases | No outbound network | `network` leases with `egress` |
| `on_behalf_of` | Any `http` request | Only a request with a principal |
| Capability recheck | Route ID, method, scope | Also the path against the template, auth class and scope hierarchy |

## Pending joint review

These parts of draft 1 are known to change. They wait for the joint review
with OzmaOS and for the A6 crypto suite, and are not changed by this
revision. The proposed direction is recorded so implementations avoid
depending on the current form.

| Topic | Draft 1 now | Proposed direction |
|---|---|---|
| Principal and session identity | `context.principal.id` and `context.session` are unqualified text. | Qualified `{mesh, id}` references as in `org.ozma.service-dispatch/1` at `549db9b`, so equal local IDs on two meshes do not collide; ambiguous legacy text is rejected before effects. |
| Provider grants | `context.scopes` from the core is the only grant. | `context` gains provider grants. Under `ozmad` an effect needs both the controller scope and the provider grant. |
| Unknown signature algorithms | An unknown algorithm ID rejects the manifest. | Unknown algorithm IDs are ignored (they do not count toward policy); forbidden or malformed entries still reject. |
| Composite signature encoding | Parts concatenated in ID order, assumed. | Taken from `org.ozma.crypto-suite/1`. |

## Reference checks

`tools/controller_capability.py` checks what the schemas cannot. For a
manifest: known algorithm IDs, signature lengths, no repeated signature, the
signing bytes, crypto policy (`any`, `threshold`, `all-of`), unique route and
resource IDs, a scope on every authenticated route, GET-only WebSocket routes,
unique parameter names, no conflicting routes and no self-requirement. For a
set: unique IDs, ABI served by the core, one provider per contract major,
resolved requirements, no cycles, no route conflict between capabilities or
with the core's reserved routes (including core tails), the policy for
unauthenticated routes, one publisher per topic and resolved exact
subscriptions; an update is checked as a set. It also cross-checks the
dispatch template, resolves routes on raw paths by precedence with parameter
values, rechecks auth and scope through the hierarchy, and computes event
deliveries through wildcard subscriptions. For the wire: frame bounds, strict JSON, envelope rules, discarding of
invalid request IDs, sender rules, refusal of capability-supplied context and
undeclared contracts, methods and topics, the capability-side inbound checks, ABI
negotiation, launch-handle revocation, lifecycle phase order, drain budget,
stream order, window and acknowledgement deadline, WebSocket 101 and 1009
rules, the body limit, handler-error results, `on_behalf_of`, rpc routing to
unavailable providers, receipt replay, conflict and scope, deadline and
cancellation outcomes, streamed receipts, launch environment, generation
fencing, and that the fault mapping is total.

The [conformance suite](../../../conformance/suites/core/test_controller_capability.py)
runs the [manifest vectors](../../../conformance/golden/controller-capability-v1.json)
and [wire vectors](../../../conformance/golden/capability-wire-v1.json). The
vectors carry real ML-DSA-65, ML-DSA-87, Ed25519 and composite signatures from
test-only keys. They are verified when the `cryptography` package provides
ML-DSA; otherwise policy is checked with any well-formed signature from a
trusted key counting. Signature lengths for the algorithm IDs are pinned in
the vectors until the crypto-suite registry is available. No capability host,
worker runtime or operating-system peer check has been qualified.
