# Draft profile: portable application runtime contract

This profile defines the language-neutral boundary used by a portable Ozma app
when it runs through an Ozma SDK implementation on OzmaOS, Windows, macOS, or
another supported host. The registered
[`org.ozma.portable-app/1`](../../schemas/runtime/portable-app-v1.schema.json)
schema defines manifest and request/result envelope shapes. It does not define
an executable format, deployment mechanism, authentication protocol, or host
security primitive.

The separate [objects, storage views and indexed search profile](object-storage.md)
governs user-visible files, object revisions, references, replicas and search.
Portable app private settings are an app-scoped key/value facility, not entries
or objects in that profile. This contract grants no filesystem, object-store,
library-search, or media-byte access; such access requires separately defined
operations and Control grants.

## Ownership and authority

The host OS/runtime authenticates the installed package and running instance,
constructs the app context, and enforces authorization. An app-supplied
`app_id`, package digest, context, or capability list is a claim/input, never
proof or authority. The host binds each request to the authenticated app,
instance, session, and package digest and rejects mismatches before side
effects. Instance and session IDs are opaque host-issued references. Native SDK
providers on each host expose the same typed contract; an OzmaOS host may
provide stronger Core integration, but the SDK alone grants no ambient host or
mesh access.

## Contract and capability negotiation

The manifest pins `sdk_contract`. Before activating an app, the host selects a
mutually supported contract revision and resolves every requested capability.
A missing or denied `required` capability rejects activation before the app
can perform side effects. A missing `optional` capability is explicitly
reported unavailable; the app must not infer it is granted. The context's
`granted_capabilities` contains only host-authorized capabilities for that
instance and session. Requests outside that set receive a typed `unauthorized`
or `capability_unavailable` denial. Unknown contract revisions fail closed
with `unsupported_version`; no silent semantic downgrade is permitted.

Capability IDs are opaque identifiers. The initial v1 baseline reserves
`org.ozma.app.settings.private` for private settings operations and
`org.ozma.app.logging.write` for log writes. A provider maps these operations
to those exact grants; no ambient filesystem, process, network, or mesh
capability is implied. A request context missing the corresponding grant is
invalid at the authorization layer and must receive a typed denial before the
provider performs a side effect. Duplicate capability IDs in one manifest are
invalid, even if their required/optional markers differ. Future operation
families require a new registry-backed capability definition rather than
provider-local interpretation.

## Private settings

At activation, the host binds the manifest's `settings.namespace` to the
authenticated app identity. Two apps declaring the same namespace still have
separate settings. Keyed operations supply a key within that binding; requests
cannot select another namespace. Writes carry a stable
`request_id` and the caller's expected revision. `accepted` means queued only;
it is not a durable acknowledgement. `committed(revision)` means the complete
new value and revision were atomically replaced and durably committed according
to the host provider's declared storage model. A reply lost after commit is
resolved with `settings.lookup` carrying the original request ID. A lookup is
scoped to the authenticated app instance and returns the recorded result if
known, or typed `not_found` if no request with that ID has been accepted.
Lookup is a read of the original write receipt; using the write ID for this
read does not conflict with the recorded write. Check authorization and replay
of an already accepted write before comparing its expected revision. Persist
the receipt and update together for the declared crash model. If receipt
history is no longer available, report `outcome_uncertain` rather than treating
the missing history as proof the write never happened.
Retrying the same request ID and identical operation/payload is idempotent;
reusing it with different content is a typed `conflict`. A host provider must document which crash model
it supports (`process_crash`, `host_restart`, or `power_loss`); the shared SDK
contract does not imply a stronger durability guarantee than that provider
has qualified. Values and aggregate namespace storage are bounded by the
manifest limits. Invalid size or quota is denied without partial replacement.
V1 has no portable settings delete operation. A committed `settings.put` with
`value: null` stores JSON null as the value at the new revision. Neither a
replacement nor host-managed removal guarantees secure erasure of earlier
values; retained copies remain subject to their own data-lifecycle contracts.

## Bounded logging

Log writes are bounded by the manifest's maximum record bytes and rate/byte
budgets. The host may drop excess records and reports `dropped` with a count and
typed reason (`quota`, `rate_limit`, or `oversize`). Logging is best effort and
is never a durable app state channel. Host policy may redact or reject
sensitive fields; the app must not put credentials, secret values, or private
settings into logs. Logging has no authority side effects.

## Typed results and denials

Every result correlates to its request ID. A `denied` result includes the
bounded typed denial object. `backend_unavailable` means the requested
operation was not served by an authorized backend; the host must not silently
fall back to a weaker or differently authorized provider. `outcome_uncertain`
is reserved for a side-effecting request whose effect may have happened but
cannot yet be resolved; clients must query using the original request ID,
not blindly create a second operation. Human-readable messages are diagnostic
only; clients branch on codes and status. Error messages contain no secret
material.

## Conformance boundary

The schema is an envelope validator, not a complete semantic validator. A
conformance suite must cover required/optional negotiation before side effects,
host-bound context mismatch, authorization denial, settings atomicity and
request lookup after a lost reply, conflicting idempotency keys, provider
declared durability levels, log byte/rate/quota drops, typed denial handling,
and explicit unsupported-version behavior. At least two independent SDK
providers must consume the same golden fixtures. Passing synthetic providers
establishes contract-model conformance only; native host security and storage
durability require separate OS-specific tests.

JSON parsing must reject duplicate object keys and non-finite numeric values
before schema validation. JSON Schema's `number` type alone is not a substitute
for a strict JSON parser.
