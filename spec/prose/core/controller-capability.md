# Controller capabilities — draft 1, revision 4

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
listed under [Revision 2](#revision-2). Revision 3 aligns signatures with the
[crypto suite](crypto-suite.md) and settles request-body, late-work,
answer-order, WebSocket authority and effect-signal rules; see
[Revision 3](#revision-3). Revision 4 defines contract ABI 1.1, a set of
additive wire and manifest features, and settles rules found while
generating the capability contracts and running the grid pilot; see
[Revision 4](#revision-4) and [ABI 1.1](#abi-11).

## Manifest

The document has three fields: `schema`, `manifest` and `signatures`. The
`manifest` object extends the `ozma-component` manifest:

| Field | Meaning |
|---|---|
| `id` | Capability ID, `^[a-z0-9][a-z0-9._-]{0,63}$`, as for components. |
| `version` | Semantic version of this build. |
| `contract` | Capability contract ABI `{major, minor}` the capability was built against. It replaces the component `core_abi` and core version bounds. A manifest that uses an ABI 1.1 field declares minor 1 or later ([ABI 1.1](#abi-11)). |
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
| `host_routes` | ABI 1.1, optional. Host names the capability claims at the edge ([Host claims](#host-claims)). |
| `dispatch` | Service-dispatch template reference. |
| `lifecycle` | Optional `health_timeout_ms` (default 5000), `drain_timeout_ms` (default 30000) and, ABI 1.1, `ping_interval_ms` (default 10000) and `ping_timeout_ms` (default 5000, less than the interval). |

### Signatures

`signatures` is a signature set as defined by the
[crypto suite](crypto-suite.md#signature-sets): one to eight independent
entries `{algorithm, key_id, signature}`, with the signature bytes in
lowercase hexadecimal. `algorithm` is a canonical ID from the algorithm
registry `org.ozma.crypto-suite/1`
([`algorithms-v1.json`](../../crypto/algorithms-v1.json)), for example
`ml-dsa-65`, `ml-dsa-87`, `ed25519`, or the composite `ml-dsa-65+ed25519`.
IDs, key and signature sizes, class and status come from that registry; this
contract keeps no algorithm table of its own. The manifest does not fix an
algorithm. In-tree manifests are signed too, so the host has one admission
path.

Manifests use the `controller-capability` signing domain of the registry,
domain string `ozma-controller-capability-v1`, with the `algorithm-id-v1`
framing. Each signature covers: the ASCII domain string, a zero byte, the
algorithm ID and then the key ID, each preceded by its length as a 4-byte
big-endian integer, then the canonical JSON of the `manifest` object. Because
the algorithm ID is signed, a signature cannot be relabelled as another
algorithm. A signature covers only the manifest, so signatures can be added or
removed without invalidating the others; policy, not the signature set,
decides what is enough. The domain is its own trust boundary: keys trusted for
component releases or any other signing domain are not consulted here, and
signatures made for another domain do not verify.

Canonical JSON is RFC 8785: no whitespace, UTF-8, and object members sorted by
the UTF-16 code units of their names, not by code points, so a name starting
with U+10000 (`D800 DC00`) sorts before one starting with U+FFFF. Numbers are
written as ECMAScript writes the IEEE 754 double they parse to; an integer
beyond 2^53 − 1 is written as that double. Manifests hold only strings,
integers, booleans, arrays and objects.

**Composite signatures.** A composite such as `ml-dsa-65+ed25519` follows the
registry's `ozma-composite-v1` construction. Its public key and signature are
the component values concatenated in algorithm-ID order (ML-DSA-65, then
Ed25519). Each component signs
`"ozma-composite-signature-v1" || 0x00 || u32be(len(id)) || id || M`, where
`id` is the composite ID and `M` the manifest signing message above, not `M`
itself. The composite verifies only if every component does. A component
lifted out of a composite therefore does not verify as a stand-alone
`ed25519` or `ml-dsa-65` signature over the manifest, even under a key with
the same bytes.

**Evaluation.** Which signatures are enough comes from the verifier's crypto
policy, an `org.ozma.crypto-policy/1` document
([crypto suite, Policy](crypto-suite.md#policy)), not from the manifest. A
policy that fails to load (an alias or unregistered ID, an algorithm the
registry forbids now in `allowed`, an unsatisfiable rule, or a `domain` other
than `controller-capability`) admits nothing. The verifier evaluates the set
at the current time:

1. It **rejects the whole set**, and so the manifest, if an entry has a
   malformed algorithm or key ID, repeats an `(algorithm, key_id)` pair, uses
   an alias spelling such as `ml-dsa-65-v1`, names a registered algorithm that
   is not a signature algorithm, has a signature whose length differs from the
   registered size, or uses an algorithm the registry forbids at that time or
   the policy lists in `forbidden`.
2. It **ignores an entry**, which then does not count and does not reject the
   set, if its algorithm ID is unknown to the verifier's registry, not in
   `allowed`, outside its policy window, deprecated without a current legacy
   opt-in, or not implemented by the verifier; or if its `(algorithm, key_id)`
   is not trusted in this signing domain, is outside its key validity, or the
   signature does not verify.
3. It applies the rule to the entries that count:

| Rule | Met when |
|---|---|
| `any` | At least one signature counts (default). |
| `all` | At least one counts and none is ignored. |
| `threshold`, `count` | At least `count` distinct trusted keys count. |
| `all-of`, `algorithms` | A signature counts for every listed algorithm. |
| `hybrid-required` | A hybrid signature counts, or a post-quantum and a classical one both count. |

Keys are trusted per `(algorithm, key_id)`: a key trusted for `ed25519` is not
trusted for `ml-dsa-65` under the same key ID, and a key trusted for a
composite is not trusted for either component. The default policy is
`{"allowed": ["ml-dsa-65"], "rule": {"kind": "any"}}`.

A hybrid policy is how a verifier refuses downgrade. Under
`all-of ["ml-dsa-65", "ed25519"]` or `hybrid-required`, a manifest whose
ML-DSA-65 signature was stripped fails. Under a policy that allows only
`ml-dsa-65+ed25519`, the classical part of a composite presented on its own
fails twice over: the key is trusted only for the composite, and the part was
signed over the composite message.

**Rollout order.** Verifiers move first. A verifier MUST implement the rules
above, in particular ignoring unknown and disallowed algorithms, before any
publisher adds a signature it may not know: draft 1 and revision 2 verifiers
reject a manifest carrying an unknown algorithm ID. To move from algorithm A
to B: deploy verifiers that accept (ignore or count) additional signatures;
register B and add it to verifier policies; publishers sign with A and B;
verifiers require B (`all-of`, `hybrid-required`, or B alone in `allowed`);
publishers stop signing with A. Key rotation follows the same order with a
second key of the same algorithm.

**Verifier-only rules.** Rule 1's registry status at a time and a policy's
`forbidden` list need a clock and a loaded policy, so only a verifier applies
them: the host at admission and when it reopens a stored manifest. A
stateless check, one without a clock or policy (a publisher's lint, the
generator, a capability SDK checking its own manifest, the reference
`verify_manifest`), applies only the time-independent parts of rule 1
(malformed entries, repeated pairs, aliases, non-signature algorithms, wrong
lengths), must not reject a set for an algorithm that is or will be
forbidden, and must not report a manifest as admitted. A manifest carrying an
Ed25519 signature beside ML-DSA-65 passes the stateless check at any time and
is rejected by the verifier from the registry's `forbidden` date
(2082758400).

The host checks the signatures against its policy and trust store before it
acts on any other field, re-evaluates them when it reopens a stored manifest
(the evaluation result does not survive a policy, registry or trust change),
and treats the publisher as local policy input. A valid signature
authenticates the manifest. It does not sandbox the capability.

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
or `websocket`; a WebSocket route lists only `GET`. ABI 1.1 adds the
optional `principals`, `client_cert` and, on WebSocket routes only,
`max_message_bytes` (1 to 16 MiB, default 32768; see WebSocket below).

**Templates.** `path` is a template of segments separated by `/`:

- static text of `[A-Za-z0-9._~-]`, which matches the same raw segment;
- `{name}`, which matches any one non-empty raw segment;
- `{name:path}`, only as the last segment, which matches one or more
  non-empty raw segments (the rest of the path), for proxies and file trees.

Parameter names are `[a-z_][a-z0-9_]*` and unique within a template. A
template matches a path exactly and does not match longer paths, so
`/api/v1/audio` matches neither `/api/v1/audio/volume` nor `/api/v1/audio/`.
Matching uses the raw, still percent-encoded path, and parameter values are
raw: `{item}` against `/api/v1/media/items/a%2Fb` is `a%2Fb`. The query
string is not part of the match.

**Root, trailing slashes and empty segments (ABI 1.1).** A template may end
in `/`: the root template `/`, `/api/v1/items/`, or a tail followed by a
slash, `/proxy/{rest:path}/`. A template ending in `/` matches only raw paths
ending in `/`, and a template without one only raw paths without one, so
`/api/v1/items` and `/api/v1/items/` are two routes of different shapes and
never conflict. The edge does not redirect between them or normalise the
path; a capability that serves both declares both. No template has an empty
segment anywhere else, and no `{name}`, static segment or tail matches an
empty raw segment, so a raw path with `//` (or `//` before a trailing slash)
matches no template and is answered 404. A tail followed by `/` matches one
or more non-empty segments and then the trailing slash: `/proxy/{rest:path}/`
against `/proxy/a/b/` gives `rest` = `a/b`, and matches neither `/proxy/` nor
`/proxy/a//b/`.

**Precedence.** Among the routes whose template matches the path and that list
the method, the core dispatches to the one of highest precedence. Two
templates are compared segment by segment from the left; at the first segment
where they differ, a static segment beats a parameter and a parameter beats a
tail. `/api/v1/users/me` therefore beats `/api/v1/users/{user_id}` for
`/api/v1/users/me`, and `/api/v1/media/files/index` beats
`/api/v1/media/files/{file_path:path}`. A path that some template matches but
no route for that method answers 405; a path no template matches answers 404.

**HTTP and WebSocket on one path (ABI 1.1).** An `http` route and a
`websocket` route may share a template and a method (`GET`). Among the routes
of the winning template, the edge takes the `websocket` route for a WebSocket
upgrade (HTTP/1.1 `GET` with `upgrade: websocket`, or an RFC 8441 extended
`CONNECT`) and the `http` route for any other request. When the winning
template has a route of one kind only, that route takes the request either
way, as in 1.0: an upgrade sent to an `http` route reaches it as a `GET`, and
a plain `GET` to a `websocket` route is an upgrade request the capability
refuses with an ordinary status. A manifest that pairs the two kinds on one
template declares ABI 1.1.

**Conflicts.** Two templates have the same shape when they are equal after
dropping parameter names. Precedence orders any two templates of different
shapes that match a common path, so two routes conflict exactly when their
templates have the same shape, their method sets share a method and they
have the same kind. Routes
that conflict cannot be loaded together, whether they belong to one
capability, two capabilities, or a capability and the core. Ownership is per
template: the core may own `/api/v1/nodes/{node_id}` while audio owns
`/api/v1/nodes/{node_id}/audio`, and two capabilities may own the same
template with different methods.

The core states its own routes as a list of `reserved_routes`, each
`{path, methods}` with an optional `id`; without `methods` an entry reserves
every method. The list is explicit; there are no reserved prefixes. The same
conflict rule applies against it, with one addition: a core route ending in a
tail reserves its whole subtree for its methods, paths with a trailing slash
included, so a capability template that can match any path the tail matches,
or that path with a trailing slash, conflicts with it even where it would win
on precedence. Core reserved routes have no kind and reserve both kinds. The core's own routes must not conflict with each other.

**Scopes.** `scope` is `read`, `write` or `admin`, the lowest scope the
caller needs, and is required unless `auth` is `none`. The scopes are ordered:
`admin` includes `write`, which includes `read`. The core sends, in
`context.scopes`, the scopes granted to the principal, not an expanded set;
a route's scope is met when any granted scope is the route's or a higher one.
An admin caller is allowed on a read route even though `read` is not in its
list. `read`, `write` and `admin` are the only scope values: the schemas
reject any other value in a route's `scope` or in `context.scopes`, and the
scope check is defined only on these three (the reference refuses others
rather than ignoring them). The core checks this before it forwards a request, and the capability
checks it again the same way. The scope tables that live in controller code
today become manifest data.

**Principals (ABI 1.1).** `principals` lists the principal kinds the edge
authenticates on a route: `["user"]` (the default), `["node"]` or
`["user", "node"]`. It is not allowed with `auth: none`. On a route that
lists `node`, the edge accepts a per-node or the controller-wide node
credential (bearer token, compared in constant time against the core's token
store), removes it, and forwards `principal = {kind: "node", id: <node ID or
"controller">}` with `scopes` equal to the route's scope and `auth_method`
`node_credential`. A credential of a kind the route does not list is answered
401 by the edge. The capability rechecks: a principal whose kind the route
does not list gets `denied`, and `auth_method` `node_credential` with a
principal that is not a node gets `invalid_request`. The route compares
`principal.id` with the node in its path itself. `service` principals arise
only on `rpc` and are never accepted on an `http` route. This replaces the
core-local `node_credentials` listing: a set check rejects a
`node_credentials` (or `client_certificates`) entry that names a route of a
1.1 manifest, which declares `principals` (or `client_cert`) instead. For 1.0
manifests the core-local listings remain transitional local policy until
those manifests move to 1.1.

**Client certificates (ABI 1.1).** TLS ends at the edge. On a route with
`client_cert`, the edge puts the certificate the client proved possession of
in the TLS handshake, if it is within its validity period, into
`context.client_cert` as `{der_b64, sha256}` (the DER leaf and its SHA-256 in
lowercase hex). The edge verifies the handshake and the validity period, not
the trust chain: the CA belongs to the capability, which decides. With
`client_cert: required` a request without a verified certificate is answered
401 by the edge, and the capability answers one that arrives without it
`denied`. `client_cert` is allowed on an `auth: none` route, whose context
then holds only `client_cert`. On a route without `client_cert` the context
never carries one (`invalid_request`), and the edge removes any
client-supplied `x-ozma-client-cert` header on every route, so legacy code
that read that header cannot be fooled.

**Unauthenticated routes.** `auth` is `required` (the default) or `none`. A
route with `auth: none` has no `scope`. The core forwards requests on it
without authenticating them: it does not answer 401, it still removes
credential headers, and the forwarded `context` is empty, with no principal,
scopes or session (on a `client_cert` route it holds only `client_cert`). A capability may declare such routes only where local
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
route by the rule above, with one exception that is checked first: a
WebSocket route never keeps a receipt (see WebSocket below). An `auth: none`
WebSocket route is therefore a write route for local policy, and must be
listed by ID, yet its upgrade keeps no receipt.

### Host claims

`host_routes` (ABI 1.1, optional) lets a manifest declare the Host names it
serves on its own listener, as an alternative to registering them at run
time through the core extension point `edge.host_route`. Each entry is
`{id, host, listener, mode}` with optional `require_session` (default
false). `host` is a lowercase DNS name of at least two labels, or `*.`
followed by one, which matches one or more further labels and never the
suffix itself. `listener` is the ID of one of the manifest's `port` leases.
`mode` is `redirect` (307 to the same path and query on the listener's
public origin) or `forward` (the edge streams request and response,
WebSocket upgrades included, between the client and the listener; the bytes
never cross the capability socket). With `require_session` the edge first
validates the browser session as on a browser-session route and answers 302
to the login page without one.

Claims are admitted like `auth: none` routes, by local policy:
`{"host_routes": {"<capability>": ["<host or *.suffix>", ...]}}`. A claim is
admitted when a policy entry equals it or is a wildcard that covers it. A set
is rejected when a claim matches one of the controller's own host names (the
core's `hosts`) or two capabilities make the same claim. The edge matches the
request's Host, lowercased with the port removed, before path routing: an
exact claim beats a wildcard, and a longer wildcard suffix beats a shorter
one. In `forward` mode the edge removes the controller's own credentials
(`authorization` carrying a controller credential, the browser session
cookie) and passes other headers and cookies, which belong to the proxied
service. Claims made through `edge.host_route` are checked against the same
policy.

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
`storage`, `secret`, `setting` or `network`, or with ABI 1.1 `host-network`
or `host-service`, and `name` says which one. A secret lease yields a scoped
handle from the core's key store, not key material.

**Host provider leases (ABI 1.1, placeholder).** `host-network` (nftables
rulesets, DHCP scopes, DNS block lists, Wi-Fi SSIDs, VLAN interfaces) and
`host-service` (configure, start, stop and reload a named host service such
as Samba, NFS or the ZFS tools; host power actions) reserve the kinds for a
privileged host provider: `ozmad` on OzmaOS, a privileged helper elsewhere.
`name` names the provider's operation family (`nftables`, `samba`). A grant
is an opaque handle for typed operations of that provider, defined by the
provider's own contract and not by this one; it never grants raw privileges
such as `CAP_NET_ADMIN`. These leases carry no `egress`. A set is admitted
only when local policy lists each one,
`{"host_leases": {"<capability>": ["<lease id>", ...]}}`, and a host without
a provider for the kind refuses to register the capability. Until a provider
exists, capabilities that need one stay in the legacy worker group.

A `network` lease declares outbound connections the capability makes. It
carries `egress`, either a destination `{protocol, host, port}` with
`protocol` `tcp`, `udp`, `http` or `https` and `host` a lowercase DNS name,
IPv4 address or bracketed IPv6 address, or `{profile}`, a named egress
profile that local policy defines for destinations known only at run time
(for example the peer controllers a grid health loop polls). `access` is
`read-write`; `name` labels the use. Whether the destination is enforced
depends on the host: under OzmaOS the provider applies it, and a conventional
host may only be able to review it. Listening ports stay `port` leases.

**Overlap (ABI 1.1).** `overlap` is `forbid` or `allow`: whether two
generations may hold the lease at the same time during a hot update. The
default is `forbid` for exclusive `storage`, `device`, `port`, `host-network`
and `host-service` leases and `allow` for every other lease; the default
applies to 1.0 manifests too, and only a 1.1 manifest may set the field. A
capability sets `allow` on an exclusive lease only when it tolerates two
holders, for example because it locks the resource itself.

**Delivery (ABI 1.1).** The core hands a worker its grants in the `register`
frame's `leases`: one entry per lease request of the manifest, none missing
and none added, each `{id, kind}` with the field of its kind and nothing
else: `path` (storage directory, device node), `name` (settings key),
`handle` (secret, `host-network`, `host-service`), `address` (port: `host:port`,
`[v6]:port`, or `fd:N` for an inherited socket) or `egress` (network: the
resolved destinations of the lease or of its egress profile). An exclusive
lease also carries `epoch`. The capability checks the list against its
manifest before its register handler runs and answers a mismatch
`invalid_request`, which fails the register. `leases` appears only in
`register`. On a 1.0 connection delivery is core-local (environment or
files) and outside this contract.

**Fencing epochs (ABI 1.1).** Each exclusive lease has an `epoch`, an integer
that the provider increases every time it grants the resource to a holder and
never decreases. A holder presents its epoch on every write to the resource,
and a provider refuses a write whose epoch is not current or whose holder no
longer holds the lease with `conflict`, changing nothing. A provider whose
writes go through its own interface (a provider rpc, an `ozmad` handle)
checks the epoch on each call. For a storage directory written directly, the
provider keeps the current epoch in a fence record it alone writes, read-only
to the holder, at the root of the area (`.ozma-lease-epoch`, decimal); the
holder compares its epoch with the record before each write and before each
commit (rename, fsync), and stops writing on a mismatch. That check is
cooperative on a conventional host; under OzmaOS the provider also revokes
the old holder's access. A provider may fence a holder without its
cooperation (it is hung or gone); a later grant still increases the epoch.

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
   grants leases and starts the generation; with ABI 1.1 it delivers the
   grants in the `register` frame (see Resources). A process capability connects and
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

**Hand-off for leases that forbid overlap.** The overlapping update above
would give an exclusive lease two holders. When any lease of the capability
forbids overlap (see Resources), the update is a hand-off instead:

1. N+1 starts and sends `hello`; it holds no leases yet.
2. The core stops dispatching to N: it removes N from its tables, and new
   requests for the capability's routes, contracts and topics are answered
   `unavailable` (HTTP 503) at the edge, or held up to their own deadline.
3. The core sends `drain` to N and, after the drain reply or deadline,
   `unregister`; it releases N's leases (or fences N if it does not answer).
4. The provider grants the leases to N+1 with increased epochs, and the core
   sends N+1 `register` with them, then `health`, then `serve`.

If N+1 fails `register` or `health`, the core unregisters it, releases its
leases and starts a new generation of the previous version, which receives
the leases with the next epochs; generations are never reused. The
capability is unavailable from step 2 until `serve`, typically the drain time
plus the start of N+1: this window is expected behaviour, not a failure. The
grid pilot measured 1.3 to 1.7 s. Capabilities whose leases all allow
overlap keep the overlapping update without a window.

**Liveness (ABI 1.1).** A connected but hung worker answers nothing, so the
core probes each connection every `ping_interval_ms` (default 10000) with
`lifecycle` `ping`, whose `timeout_ms` is `ping_timeout_ms` (default 5000).
`ping` is accepted in every state after `hello` (`bound`, `registered`,
`serving`, `draining`), changes no state and keeps no receipt. A capability
SDK answers it `{"Ok": {}}` from the same dispatcher that runs handlers, so a
blocked event loop or a full handler pool fails it, without calling capability
code. A ping without a reply by its deadline is a miss; a reply clears the
count. After two consecutive misses the connection is hung: the core stops
dispatching to the generation, resolves its outstanding requests as
`uncertain`, closes the connection and has the workload backend fence the
worker before any replacement starts. On a 1.0 connection the core sends
`health` instead, with the same interval, deadline and miss rule.

**Readmit after a controller restart (ABI 1.1).** The workload backend keeps
a durable record of each running generation: capability, generation, launch
handle, process and whether it reached `register`, readable only by the
core's account. After the controller restarts it rebinds the socket at the
same path and re-issues the recorded launch handles. A worker whose
connection was lost reconnects (with backoff) and sends `hello` with
`readmit: {generation, phase}`, the generation its handle is bound to and the
state it was in (`registered`, `serving` or `draining`). The core answers:

- `denied` for an unknown or revoked handle, or a `generation` other than
  the handle's;
- `conflict` when the generation already has an open connection (one
  connection per generation), or when the core holds no registration record
  for it (the worker then exits and the backend fences it);
- `invalid_request` for `readmit` in a hello that offers contract minor 0;
- otherwise the hello result with `readmitted: true`, `phase: "registered"`
  and `core_receipts`, `kept` or `lost`.

A plain `hello` (without `readmit`) for a generation that the core recorded
as registered gets `conflict`: a reconnect must say so. The readmitted
connection starts in `registered` whatever phase the worker reports; the
core sends `health` and then `serve`, or `drain` and `unregister` if it
retires the generation (for example because the stored manifest no longer
passes its re-evaluated signatures). The capability keeps its instance
receipts, so a retry of work that committed while it was disconnected
replays. Replies are never sent on a new connection: work that finishes
after the connection was lost goes only to its receipt. Leases stay as
granted and are not delivered again. Streams (request and response bodies,
WebSockets) of the old connection have ended. Requests the capability had
outstanding at the loss are `uncertain` as for any lost connection; when
`core_receipts` is `lost`, the core no longer knows them, and the capability
must not resend them with the same request ID, which would run them again; it
reconciles by reading state. When it is `kept`, an exact retry is replayed as
usual. A 1.0 worker has no reconnect: it exits on connection loss and the
backend fences it before starting a new generation.

**Phase order.** On the capability end a connection starts `bound` after
`hello`. A `lifecycle` frame is accepted only in these states:

| Phase | Accepted while | State after |
|---|---|---|
| `register` | `bound` | `registered` |
| `health` | `registered`, `serving`, `draining` | unchanged |
| `serve` | `registered` | `serving` |
| `drain` | `registered`, `serving` | `draining` |
| `unregister` | `bound`, `registered`, `serving`, `draining` | `unregistered` |
| `ping` (ABI 1.1) | `bound`, `registered`, `serving`, `draining` | unchanged |
| readmit (ABI 1.1, `hello`) | `registered`, `serving`, `draining` | `registered` |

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

**JSON fidelity.** JSON values on the wire (`args`, `rpc` results, `event`
`data`) keep their object member order and their integers exactly, however
large: a receiver must not reorder members or round integers outside
±(2^53 − 1) when it hands a value to a handler or forwards it, so a Rust
capability decodes them with order preserved and arbitrary-precision numbers
(for serde, `preserve_order` and `arbitrary_precision`), and a Python one with
the standard library. HTTP bodies travel as bytes in `body_b64` and stream
chunks and are never re-serialised. The canonical form of the receipt
digest and of manifest signing (RFC 8785, integers beyond 2^53 − 1 as
doubles) is a separate, lossy form used only for those bytes and never
replaces the value. Rejecting `NaN` and `Infinity` is an intended difference
from the legacy controller, which stored `NaN`.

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

With ABI 1.1 the hello may also carry `readmit` and the result `readmitted`,
`phase` and `core_receipts` ([Lifecycle](#lifecycle)).

### ABI 1.1

Draft 1 defined contract ABI 1.0. Revision 4 defines 1.1. A core that
implements revision 4 serves 1.1; a capability SDK offers the minor it
implements. The negotiated minor is the one the capability offered, and the
core answers `unsupported` when it is lower than the `contract` minor of the
capability's manifest, since the manifest then relies on 1.1 features. The A4
contract is unpublished, so revision 4 adopts qualified principal/session
references directly; no deployed-wire compatibility fallback is required.

On a connection that negotiated 1.0, neither side sends a 1.1 field, so a 1.0
capability never receives a 1.1 frame. A 1.0 connection cannot carry an
end-user principal or session: the core does not translate qualified identity
back to unqualified text, and a request that requires identity is rejected
before dispatch. The core leaves out `auth_method` and
`client_cert` from contexts, sends `health` instead of `ping`, never sends
`register` `leases` (delivery is then core-local), answers a caller's streamed
`rpc` to that provider `unsupported` before dispatch and removes
`response_stream` from calls to it (it answers inline), and limits WebSocket
messages to one chunk of 32 KiB. A 1.0 worker cannot be readmitted. A
receiver that gets a 1.1 field on a 1.0 connection answers `invalid_request`.
The 1.1 fields are:

| Where | Field |
|---|---|
| `hello` | `readmit`; result `readmitted`, `phase`, `core_receipts` |
| `http` context, `rpc` context | qualified `principal.ref` and `session`; `auth_method`; `http` also `client_cert` |
| `rpc` | `streamed`, `response_stream`; a streamed result |
| `stream` | `continues` |
| `lifecycle` | phase `ping`; `leases` in `register` |
| manifest | route `principals`, `client_cert`, `max_message_bytes`; templates ending in `/`; an `http` and a `websocket` route on one template; `host_routes`; lease kinds `host-network`, `host-service`; lease `overlap`; `lifecycle.ping_interval_ms`, `ping_timeout_ms` |

A manifest that uses a 1.1 manifest field declares `contract` minor 1 or
later and is not admitted by a core that serves only 1.0.

**Qualified identity (ABI 1.1).** In HTTP and RPC contexts, `principal` uses
`{kind, ref: {mesh, id}}`; `session` uses `{mesh, id}`. Both reference
components are nonempty ASCII alphanumeric plus `._-`, at most 128 bytes.
Equality requires both `mesh` and `id`. `mesh` is the stable mesh ID of the
authority that authenticated the principal. `on_behalf_of` remains a request
ID; the core resolves it to the in-flight request and copies its qualified
principal/session from trusted context. Event envelopes identify their
publisher, not an end-user principal; if a future effect-capable event carries
end-user identity, it must use the same qualified shape. Cross-mesh node
principal issuance remains for joint review.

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
`authorization`, `cookie`, `proxy-authorization` and `x-ozma-client-cert`,
hop-by-hop headers (`connection`, `keep-alive`, `proxy-connection`, `te`,
`trailer`, `transfer-encoding`, `upgrade`) and every header whose name
starts with `ozma-` before forwarding, on every route. Credentials reach a
capability only as `context`. The edge itself answers 401 for missing
credentials on a route that requires authentication, 404 for no route, 405
for a method no matching route lists, 400 for bad body framing (below) and
413 for a declared `content-length` over `max_body_bytes`, all before
dispatch.

**Content-length.** The edge answers 400, before dispatch, for a request
with more than one `content-length` field, a list value (`7, 7`, even with
equal members), a value that is not 1 to 16 ASCII digits, or both
`content-length` and `transfer-encoding`. Leading zeros are allowed. The
core never forwards `transfer-encoding`: body framing is the wire's. A
forwarded request therefore carries at most one `content-length`, and the
capability answers `invalid_request` (an inbound check, no receipt) for a
`transfer-encoding` header, a repeated or malformed `content-length`, an
inline body whose decoded length differs from it, or a non-zero length with
neither an inline nor a streamed body. A streamed body completes only with
exactly the declared length (below). The same rules apply to an `http`
result: a repeated or malformed `content-length`, or one that differs from
the length of `body_b64`, is an invalid response (`backend_unavailable`); a
streamed result that ends short of its declared length is aborted to the
client. These checks hold on 1.0 connections too: a conforming core never
sent such frames.

`context` is empty on an `auth: none` route, except for `client_cert` on a
`client_cert` route. On any other route it holds the principal and the
scopes granted to it; `scopes` appears exactly when `principal` does, and
`session` only with a principal. On a 1.1 connection the core also sends
`auth_method` with every principal, one of:

| `auth_method` | The principal authenticated with |
|---|---|
| `password` | Credentials checked by the core on the request itself (reserved; no route does this today). |
| `jwt` | A controller bearer JWT, from `authorization` or, on a WebSocket upgrade, the `token` query parameter. |
| `browser_session` | The browser session cookie, validated through the core's browser-session extension. |
| `node_credential` | A per-node or the controller-wide node token, on a route whose `principals` list `node`. |
| `client_cert` | A verified TLS client certificate that the core maps to a principal. |
| `wireguard` | The trusted WireGuard source address. |
| `share_grant` | A share grant token. |
| `none` | Controller authentication is disabled (development mode). |

A capability treats a missing `auth_method` (a 1.0 connection, or a core
that did not send it) as unknown and denies a rule that depends on it; for
example a JWT-only rule checks `auth_method == "jwt"`. `on_behalf_of` copies
`auth_method` with the principal.

**Edge authentication rules.** On a `websocket` route the edge also accepts
a JWT in the `token` query parameter (browsers cannot set `authorization` on
an upgrade) and removes every `token` parameter from the forwarded `query`.
On an `http` route `token` is an ordinary parameter and never a credential.
The `scope` of a WebSocket route is checked at the upgrade, so it is answered
401 or 403 instead of being closed after the 101.

**Cookies.** The edge removes `cookie` from every request, `auth: none`
routes included; a capability never receives a cookie and cannot
authenticate by one. On a route that local policy lists under
`browser_session`, a request without `authorization` that carries the
browser session cookie (`ozma_session`) is authenticated by the core's
browser-session extension; the edge forwards the resulting user principal
with `session` and `auth_method: browser_session`, scopes from the core's own
user record, and still no cookie. On such a route a write method (any but
`GET`, `HEAD`, `OPTIONS`) also needs an `Origin` equal to the controller's
origin, or without `Origin` a `Referer` under it, and is answered 403
otherwise, because a browser sends the cookie cross-site. A listed route
must require authentication.

**Response headers.** From an `http` result the edge removes hop-by-hop
headers, `content-length` (it sets its own) and every header whose name
starts with `ozma-`: those are instructions to the edge, such as the core's
node forward (`ozma-node-forward`), which it acts on and never forwards. It
removes `set-cookie` except on routes that local policy lists under
`set_cookie` for the capability, and there forwards a `set-cookie` only when
its cookie name is one the capability may set (local policy
`set_cookie_names`; by default `ozma_session` for the browser-session
contributor and none for others), it has `Secure`, `HttpOnly` and `SameSite`
`Lax` or `Strict`, and no `Domain` (host-only). Others are dropped and logged
by capability and route ID.

**HEAD.** The edge answers `HEAD` from manifest data. A `HEAD` request goes
to a route that lists `HEAD`. Otherwise an `http` route that lists `GET`
serves it: the edge forwards the request with method `GET`, so the
capability's own method check passes and the request keeps no receipt, then
returns the status and headers and drops the body. In precedence a `GET`
route counts as listing `HEAD`, and among the routes of the winning template
one that lists `HEAD` wins. WebSocket routes never serve `HEAD`.

**CORS.** CORS is core-local policy (`cors`: allowed origins, whether
credentials are allowed, the preflight `max_age`), applied only at the edge.
The edge answers a preflight (`OPTIONS` with `Origin` and
`access-control-request-method`) itself and never forwards it, even to a
route that lists `OPTIONS`: 404 when no route matches the path, 403 without
CORS headers for an origin the policy does not list or a method no matching
route serves, otherwise 204 with the methods the matching routes serve
(implicit `HEAD` included). On other responses it removes capability
`access-control-*` headers and, for an allowed `Origin`, adds its own
`access-control-allow-origin`, `vary: origin` and, if the policy allows
credentials, `access-control-allow-credentials`. An `OPTIONS` request that is
not a preflight goes to a route that lists `OPTIONS`.

**Error profile.** The edge's own answers (401, 403, 404, 405, 413 and the
fault mapping) use one of two core-local profiles, `error_profile`, applied
only at the edge. `a4` uses the bodies under [Faults](#faults) and the scope
hierarchy. `legacy` (the default until the public contract changes) keeps
what legacy clients see: 401 `{"error": "Authentication required",
"auth_enabled": true}`, 403 `{"detail": {"code": "insufficient_scope",
"message": "Scope '<scope>' required"}}`, 404 `{"detail": "Not Found"}`, 405
`{"detail": "Method Not Allowed"}`, other statuses as `a4`; and the legacy
scope rule, under which `admin` implies every scope and otherwise the scope
must be granted exactly (`write` does not imply `read`). The legacy rule
never allows more than the hierarchy, so the capability's recheck never
refuses what the edge let through. Capabilities always see A4 semantics:
faults, contexts and the hierarchy.

Route IDs are unique within one capability only; two capabilities may both
have a `discovery` route. A forwarded request is identified by the capability
it is sent to and the route ID.

The capability end rechecks a forwarded request before it runs it: a route it
does not serve, a `path` the route's template does not match, or a route
that is not the highest-precedence route of this capability for the method
and path, gets `not_found`. For example, media answers `not_found` to a
request naming `files` (`/api/v1/media/files/{file_path:path}`) for
`/api/v1/media/files/index`, because its own `files-index` route takes
precedence there; a method the route does not list gets `invalid_request`; on an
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

One WebSocket message is one `text` or `binary` chunk of at most 32 KiB. On
a 1.0 connection there is no fragmentation across frames, and a side that
has to forward a larger message (the edge from its client, the capability
from its application) closes the socket with `close_code` 1009 instead.

**Fragments (ABI 1.1).** A route's `max_message_bytes` (default 32768, at most
16 MiB) bounds a message in either direction. A message over 32 KiB is sent
as consecutive chunks of the same kind, each of at most 32 KiB, every one but
the last with `continues: true`. Fragments need not match the client's
WebSocket frames; the edge reassembles or re-fragments freely. `continues`
appears only on `text` and `binary` chunks of a WebSocket stream; a chunk of
the other kind before the message ends is `invalid_request`. A receiver that
counts a message past `max_message_bytes` (and a sender before sending one)
closes the socket with 1009. A `close` while a message is incomplete
discards the partial message. Each fragment is a frame for the window and
acknowledgements. The growing event snapshot is the motivating case.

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
that direction. On a WebSocket, `close` may carry the `close_code`. The edge
handles WebSocket ping and pong itself.

**Ending a request body.** On an HTTP request body, a `close` chunk means:

| `close` | Body |
|---|---|
| no code, and the declared `content-length` received (or none declared) | complete |
| 1009 | stopped at `max_body_bytes`; answered with HTTP 413 (below) |
| 1011, or any other code (for example 1000 or 1001 before the declared end) | aborted |
| no code before the declared `content-length` | aborted |

A capability does not run an effect on an aborted body as if it were
complete. Its handler sees the abort (an ASGI adapter delivers
`http.disconnect`). If the request has not been answered, the capability
answers `{"Err": "uncertain"}`, and for a receipted request that result is
the receipt, so an exact retry replays `uncertain` instead of running again.

**Acknowledgement.** The receiver acknowledges each `stream` frame with
`{"Ok": {}}` when it has consumed it: handed it to the application or the
client connection, or dropped it under a rule above. Reading it off the socket
is not enough, so the acknowledgements carry backpressure. A sender keeps at
most `stream_window` unacknowledged frames per stream. A frame that arrives
while `stream_window` frames of its stream are unacknowledged gets
`resource_exhausted`. A `close` chunk is exempt and may exceed a full window by
one, so a stalled stream can still be ended.

**Streamed responses after the answer.** An `http` request answered with
`streamed: true` (and, with ABI 1.1, an `rpc` answered with a streamed
result) is still running while its response body streams. That stream is
work of the request and is capped like late work: it must end by the
request's deadline plus the capability's `drain_timeout_ms`. At that point
the sender ends it with `close` 1011, the core aborts the client response,
and the receipt, if the request keeps one, is `uncertain`. This holds for
read and write routes alike; a route that serves long transfers sets its
`timeout_ms` (up to 300000) to cover them. A WebSocket is not capped: it
lasts until a close, abandonment or connection loss.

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

**Streamed rpc (ABI 1.1).** Inline `args` and results are bounded by the
64 KiB frame, and bulk data such as `nodes.http` bodies or storage blobs
needs more. A call with `streamed: true` is followed by `stream` frames
whose `stream` is the call's request ID, carrying `data` chunks and ending
with `close`; `text`, `binary` and `continues` are `invalid_request` there.
`close` without a code completes the body; any code aborts it, as for an
HTTP request body; a receiver that stops a body over its own limit closes
with 1009 and answers `resource_exhausted`. A call with `response_stream:
true` lets the provider answer `{"Ok": {"streamed": true, ...}}`, with
metadata beside `streamed`, followed by `data` chunks and `close` in the
other direction. With `response_stream` the top-level `streamed` member of
the result is the wire's marker; a streamed result to a call without
`response_stream` is an invalid response (`backend_unavailable`). The core
relays the frames between the two connections with its own request ID
toward the provider, so stream IDs are per connection; window and
acknowledgements apply per hop, with the call's `timeout_ms` as the
acknowledgement deadline. Receipts follow the streamed-exchange rules: the
digest covers the call without the body bytes, so a caller that needs the
body bound to the request ID puts a digest of it in `args`, and a retry of a
call answered with a streamed result gets `uncertain`. The response stream is
capped as above. A streamed call to a provider that negotiated 1.0 is
answered `unsupported` by the core before dispatch.

A call made while handling a request may set `on_behalf_of` to that request's
ID. The core decides. It accepts an `http` or `rpc` request whose context
carries a principal, that it has in flight to the caller on the caller's
current generation, and then copies that request's principal, granted scopes
and session into the forwarded context. Anything else (an `event`, an `http`
request on an `auth: none` route, an `rpc` without a principal, a request
already answered or fenced, another generation) gets `denied`. A capability SDK may check the same rule before
sending, but the core's check is the one that counts.

A WebSocket upgrade is answered by its 101, but its socket stays open. A call
made while the socket is open may name the upgrade's request ID (the stream
ID): the core copies the upgrade request's principal, granted scopes and
session, as for any other `http` request, so the call acts for the user who
opened the socket and for no one else. From the first `close` chunk in either
direction, abandonment of the stream, or loss of the connection, the upgrade
can no longer be named and a call naming it gets `denied`. An upgrade on an
`auth: none` route has no principal and cannot be named.

**Close ends authority on arrival.** "From the first `close` chunk" means
the moment the close arrives at the side that checks. At the core, the
upgrade stops being nameable when a close from the client reaches the edge
or a close frame from the capability is read from its socket, before it is
forwarded or acknowledged; a call read after that gets `denied`, even if the
capability has not yet seen the client's close. A call read before it keeps
the authority it was given, and calls already forwarded are not recalled.
Frames on one connection are processed in order, so a call the capability
sent before its own close is accepted. At the capability, the SDK treats the
upgrade as closed when the core's close frame is read, not when the
application consumes it.

**No fallback to the capability's own authority.** A capability SDK's
call through a request it is handling (an `exchange.call()`) uses
`on_behalf_of` exactly when that request carries a principal. Once such a
request can no longer be named (answered, fenced, its socket closed or
abandoned, its connection lost), the SDK refuses the call with `denied`
before sending it, and the core denies it if sent. The SDK never retries or
sends the call without `on_behalf_of`, which would run it with the
capability's own authority instead of the user's. A request without a
principal (an `event`, a request on an `auth: none` route, an `rpc` without
one) calls with the capability's own authority, before and after it is
answered. A capability that means to act on its own authority makes the call
outside the exchange. When the core ends
the principal's session or revokes the credential the upgrade was authorized
with, it closes the socket with 1008, which ends the authority with it.

### event

A capability publishes `{topic, major, data}` for a topic it declared in
`events.publish`; a publish on another topic gets `denied`. The frame is
checked against the schema first and the declaration second, so a publish on a
wildcard topic gets `invalid_request` even when the topic is also undeclared.
A capability SDK may refuse such a publish locally before sending. The core delivers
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
request ID. WebSocket upgrades and the `ping` liveness probe keep none. The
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

**Limit on late work.** Receipted work that continues past its deadline may
run until the deadline plus the capability's `lifecycle.drain_timeout_ms`
(default 30000). At that point the receiver cancels it, and its receipt
follows the rules above: `uncertain` if an effect may have started. Late work
therefore never outlives its deadline by more than a drain would allow.
Unreceipted work (read-scope `http`) past its deadline may be cancelled at
once.

**A handler that returns after the cap.** Some handlers cannot be stopped (a
thread, a blocking call) and return after the receiver cancelled them at the
limit. Their result is discarded and logged: it does not replace the
`uncertain` receipt, and where the cancellation dropped the receipt because
no effect had started, it does not create one. A retry that already learned
`uncertain` and a later retry therefore get the same answer, and a request
whose receipt was dropped runs again on retry. After cancellation the effect
signal is closed: `effect_starting()` and `no_effect_yet()` are refused, so an
SDK stops a late handler from beginning an effect it can still see.

**When an effect may have started.** Before the handler is invoked, no effect
has started. Once it is invoked, an effect counts as started, unless the SDK
offers, and the handler uses, an explicit signal that it has not started one
yet: for example `no_effect_yet()` at the start of a handler that first
validates or reads, then `effect_starting()` before its first write. Work
cancelled while that signal holds keeps no receipt, so a retry runs it. The
signal ends at `effect_starting()` and cannot be given again for the same
request; a handler that gives it wrongly breaks at-most-once for that request.
Without the signal (for example, a Python task cancelled at an arbitrary
await), invoked means started. Fencing at `drain`, `unregister` or connection
loss follows the same rules.

**Order of answers.** The capability end answers a request from the core in
this order:

1. Inbound checks: `not_found`, `invalid_request`, `unsupported` and `denied`
   as listed under each operation. These are answered without looking up or
   keeping a receipt, so a corrected retry with the same request ID runs.
2. The receipt lookup, for a request that keeps one: a recorded result is
   replayed, a changed digest gets `conflict`, and a retry of running work
   waits.
3. The lifecycle state: a new `http`, `rpc` or `event` request while not
   `serving` gets `unavailable`, and the receipt begun in step 2 is dropped.

So an exact retry of a committed request is replayed while draining, and a
request refused in step 1 or 3 leaves nothing behind.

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
granted scopes and session for `http`, with ABI 1.1 also `auth_method` and, on
a client-certificate route, `client_cert` (nothing else on an `auth: none`
route); the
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

## Revision 3

Revision 3 changes revision 2 as follows. Contract ABI stays 1.0, the schema
identifiers and both schemas are unchanged, and manifests that verified under
revision 2 with non-composite signatures still verify byte for byte.

| Area | Revision 2 | Revision 3 |
|---|---|---|
| Algorithm table | Local sizes, assumed | `org.ozma.crypto-suite/1` registry: IDs, sizes, status, signing domain |
| Unknown algorithm ID | Rejects the manifest | Ignored; does not count |
| Set rejection | Unknown ID, wrong length, duplicate | Malformed entry, duplicate `(algorithm, key_id)`, alias spelling, non-signature algorithm, wrong length, algorithm forbidden by registry or policy |
| Policy | `allowed` and `any`/`threshold`/`all-of` | A valid `org.ozma.crypto-policy/1` document; adds `all`, `hybrid-required`, `forbidden`, windows, legacy opt-ins and time |
| Trust | By key ID with an algorithm | By `(algorithm, key_id)`, optional validity window |
| Composite | Parts sign `M` | Parts sign `"ozma-composite-signature-v1" \|\| 0x00 \|\| lp(id) \|\| M` |
| Canonical JSON | RFC 8785 | Stated: UTF-16 code-unit key order; integers beyond 2^53 − 1 as doubles |
| Rollout | — | Verifiers accept additional signatures before publishers add them |
| HTTP body `close` | 1011 aborted | Any code other than 1009, or a short body, is aborted; unanswered: `uncertain`, kept as the receipt |
| Late receipted work | Runs to completion | Cancelled at deadline + `drain_timeout_ms` |
| Answer order | Unstated | Inbound checks, then receipt lookup, then `unavailable` |
| `on_behalf_of` and WebSocket | Upgrade answered, so denied | Allowed while the socket is open, with the upgrade's authority |
| Effect started | Unknown means started | Optional `no_effect_yet` signal; without it, invoked means started |
| Capability recheck | Route ID, method, path, auth, scope | Also precedence among the capability's own routes; route IDs per capability |
| Scope values | Schema enum | Stated: exactly `read`, `write`, `admin` |
| Publish checks | Unstated | Schema, then declaration |

## Revision 4

Revision 4 changes revision 3 as follows. It defines contract ABI 1.1; every
change is additive except where the table says otherwise. The schema
identifiers do not change; both schemas gain optional fields, and documents
valid under revision 3 stay valid. Manifests that verified under revision 3
still verify byte for byte.

| # | Area | Revision 3 | Revision 4 |
|---|---|---|---|
| 1 | `exchange.call()` after the exchange ends | Unstated; an SDK fell back to the capability's own authority | Refused with `denied`, never sent without `on_behalf_of`; requests without a principal still call with the capability's authority |
| 2 | Streamed response after the answer | Unbounded while acknowledged | Capped at deadline + `drain_timeout_ms`: close 1011, receipt `uncertain`; WebSockets not capped |
| 3 | Handler returning after the late-work cap | Unstated | Result discarded; the `uncertain` receipt stays, a dropped receipt is not recreated; effect signal closed |
| 4 | `content-length` | Unstated | Repeated, list or malformed, or with `transfer-encoding`: edge 400, wire `invalid_request`; inline body must equal it; same for results (`backend_unavailable`); `transfer-encoding` never forwarded (applies to 1.0) |
| 5 | Forbidden-at-time signature checks | In rule 1 | Verifier only; a stateless check must not apply them or report admission |
| 6 | WebSocket close | Ends authority "from the first close" | On arrival at the checking side, before forwarding or acknowledgement |
| 7 | Controller restart | Workers exit | ABI 1.1 `hello` `readmit`, one connection per generation, restart in `registered`, `core_receipts` kept or lost |
| 8 | Hung worker | Undetected | `lifecycle` `ping` every `ping_interval_ms` (10000) with `ping_timeout_ms` (5000); two misses: fence; `health` on 1.0 |
| 9 | Node principals | Core-local `node_credentials` | Route `principals` (`user`, `node`); core-local listing rejected for 1.1 manifests, transitional for 1.0 |
| 10 | Bulk rpc | 32 KiB inline | `streamed` and `response_stream` rpc with `data` stream frames |
| 11 | mTLS and WebSocket credentials | Core-local `client_certificates`, header | Route `client_cert`, `context.client_cert`; `?token=` on WebSocket upgrades only, removed |
| 12 | Templates | No root, trailing slash or shared HTTP/WebSocket path | `/` and trailing-slash templates; empty segments match nothing; `http` and `websocket` routes may share a template |
| 13 | WebSocket messages | One chunk ≤ 32 KiB | Fragments with `continues` up to route `max_message_bytes` (≤ 16 MiB) |
| 14 | `auth_method` | Core extension | `httpContext` and `rpcContext` field, eight values, on 1.1 connections |
| 15 | Host providers | No lease kind | Placeholder kinds `host-network`, `host-service`, admitted by local policy `host_leases` |
| 16 | Cookies | `cookie` removed | Also browser-session authentication with the Origin check, and the `set-cookie` filter; response `ozma-*`, hop-by-hop and `content-length` removed |
| — | Host names | `edge.host_route` only | Optional manifest `host_routes` under local policy `host_routes` |
| 17 | Lease delivery | Not in the contract | `register` `leases` with kind fields and epochs |
| 18 | Fencing | None | Monotonic `epoch` per exclusive lease, checked by the provider on every write; fence record for storage |
| 19 | Hot update with exclusive leases | Overlapping generations | Lease `overlap`; hand-off (drain, release, epoch, grant) with an expected unavailability window. Changes the update procedure for 1.0 manifests with such leases |
| 20 | HEAD and CORS | Unstated | Edge answers both; implicit `HEAD` from `GET`; CORS from core-local policy |
| 21 | Error bodies | `{"detail": "<fault>"}` | Core-local `error_profile` `legacy` (default) or `a4` at the edge only |
| 22 | JSON values | Unstated | Member order and exact integers preserved; canonical form only for digests and signatures; `NaN` still rejected |
| — | ABI | 1.0 | 1.1, negotiated; no 1.1 field on a 1.0 connection; hello minor below the manifest's is `unsupported` |

## Pending joint review

### A44 provider grants

The A4 contract is unpublished. The historical SDK pins `549db9b` and
`cb78be1` are evidence; their lease-identity difference is not a wire
compatibility requirement.

Provider effects require both controller authorization for the dispatched
route and a provider grant. Neither authorization implies the other. The core
places `context.provider_grant` on HTTP, RPC, and effect-capable event
deliveries. It has `version: 1` and a `grants` array. Each entry contains the
provider's canonical qualified identity `{mesh,id}` and an opaque `pg1_` token
whose unpadded base64url suffix decodes to 32 bytes. Provider references in a
single array are unique. A provider accepts exactly one entry matching its
canonical identity. It denies absent, duplicate, unknown-version, malformed,
wrong-audience, and otherwise ambiguous grants. The provider identity is only
a selector; it conveys no authority. No legacy or implicit-grant fallback is
permitted. Absence of `provider_grant` means no grant is present; if the field
is present its `grants` array must contain at least one entry. An empty array
is malformed.

After the route is authorized, the core obtains a grant over an authenticated
controller-to-provider channel. The provider allowlists the authenticated
controller identity, derives every claim from that trusted issuance request,
and never trusts scope or claims supplied by a capability. It stores only the
token hash alongside its authorization record. The provider intersects the
controller's route decision with its own policy before issuing. A grant binds the issuer and
provider audience; route and protocol method; effective controller scope and
authentication constraints; principal and session as qualified identities,
including explicit absence; verified `on_behalf_of` caller as capability ID
and generation, including absence; target capability ID and generation;
dispatch, manifest revision, and process instance; request or event delivery
identity; and provider policy decision ID and revision. Missing or mismatched
claims deny.

Provider claims authorize canonical operation/object pairs. The provider
registry defines which operations are object-free. An empty object list
authorizes only those declared object-free operations. Missing, unknown, or
mismatched operation or object fields deny. Grants expire no later than the
request deadline and have a provider-configured maximum lifetime. The provider
uses a monotonic authorization revision. Issuance records the revision and
decision; authenticated policy updates and revocations advance revision.
Providers reject stale or unknown freshness. The provider-configured
stale-authority window is at most 30 seconds and applies only to cached
authenticated authority state; it never extends grant expiry. If the provider
cannot establish freshness before effect admission, it denies the effect (or
reports `unavailable` if freshness cannot be checked); no effect was admitted.
A grant-issuance failure is likewise `denied` or `unavailable` and cannot be
reported as an admitted effect. When the provider is unreachable, the
controller reports `unavailable` if it can establish the effect request never
reached admission. If the request may have reached admission but its status or
reply is lost, the controller reports `uncertain`, not `denied` or
`unavailable`.

Revocation is serialized by the provider against effect admission. The durable
effect-admission record is the linearization point: an effect admitted before
revocation may finish and must be reconciled; one not admitted before
revocation must not execute. Provider receipt lookup and replay recheck current
grant validity, audience, freshness, expiry, and revocation before returning
any receipt. An expired or revoked grant cannot reveal a prior result. The
controller likewise reauthorizes the route before replaying its request
receipt.

The provider receipt key is `(authenticated controller identity, target
capability ID, target generation, request or delivery ID, effect_id)`. The
target identity prevents collisions between capabilities or generations.
Dispatch and process instance are grant claims, but are not receipt-key parts:
they may change on restart or regrant while the logical request and effect
remain the same. The capability supplies a stable `effect_id` for one logical
effect, unchanged across retry, redelivery, process restart, and regrant. It is
unique within that request/delivery and binds to canonical operation, object,
and payload digest. Exact repeats replay the recorded outcome; reuse with
different content returns `conflict`. Providers persist a `Pending` record
before external execution. A `Pending` record with unknown outcome is never
executed again automatically: the provider reconciles with downstream
idempotency or reports `uncertain`. An adapter must use downstream idempotency
or a reconciliation mechanism; it must not claim at-most-once effects when it
cannot establish them.

For every core-to-capability event delivery, envelope `request_id` MUST equal
`context.delivery_id`. The core keeps that value stable when it redelivers the
same event to the same target generation; it uses a different value for a
different target generation. Thus event redelivery is an exact request retry
for receipt purposes. Event `seq` remains publisher ordering metadata, not an
effect ID. Direct provider effects from HTTP/RPC stream frames are
unsupported: frame sequence is not a stable logical effect identity. Effects
must be submitted through the request's ordinary effect interface and use an
explicit stable `effect_id`.

If wall time is unavailable, moves backwards, or cannot be checked against the
provider's monotonic time anchor, the provider fails closed for new admission.
The provider persists expiry, revision, and receipt state before acknowledging
admission. A crash before durable admission means no effect was admitted; a
crash after admission with no known result leaves `Pending` and requires
reconciliation. Revocation racing an admitted effect follows the linearization
rule above. Logs may contain identifiers, decisions, revisions, and outcome
states, but never grant tokens, bearer credentials, or secret payload bytes.

## Reference checks

`tools/controller_capability.py` checks what the schemas cannot. For a
manifest: the signature set rules against the crypto-suite registry, the
signing bytes and composite construction, policy loading and evaluation with
all five rules, time and trust per `(algorithm, key_id)`, unique route and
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
cancellation outcomes, the late-work limit, the order of answers, the effect
signal, request-body endings, WebSocket `on_behalf_of`, capability-side
precedence, streamed receipts, launch environment, generation
fencing, and that the fault mapping is total. For revision 4 it checks ABI
1.1 gating of frames and manifests, route principals and client
certificates in the recheck, root and trailing-slash templates and shared
HTTP and WebSocket templates in resolution and conflicts, Host claims and
host leases against local policy, content-length on requests and results,
the edge's request, query, response, `set-cookie`, browser-session origin,
implicit `HEAD`, CORS and error-profile rules, the exchange-call rule,
WebSocket authority on close arrival, the cap on streamed responses and on
late handler returns, readmit, the liveness probe, streamed rpc routing,
WebSocket fragments, lease grants, fencing epochs, the hot-update plan and
JSON fidelity.

The [conformance suite](../../../conformance/suites/core/test_controller_capability.py)
runs the [manifest vectors](../../../conformance/golden/controller-capability-v1.json)
and [wire vectors](../../../conformance/golden/capability-wire-v1.json); the
revision 4 vectors are in their `revision_4` sections, with the ABI 1.1
example manifest `example.edge` in `manifests_r4`, signed with ML-DSA-65 and
the ML-DSA-65+Ed25519 composite. The
vectors carry real ML-DSA-65, ML-DSA-87, Ed25519 and composite signatures from
test-only keys. They are verified when the `cryptography` package provides
ML-DSA; otherwise policy is checked with any well-formed signature from a
trusted key counting. Algorithm sizes come from the vendored crypto-suite
registry; the manifest vectors' `algorithms` section is a copy kept for
earlier readers and is checked against it. The suite also checks the signing
and composite framing against the crypto-suite `framing_cases`, canonical JSON
against its `jcs_cases`, the composite known-answer vector, and that every
vector policy is a valid `org.ozma.crypto-policy/1` document. No capability host,
worker runtime or operating-system peer check has been qualified.
