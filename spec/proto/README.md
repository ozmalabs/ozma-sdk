# Ozma protocol proto schema

`spec/proto/` (this directory) is the source of truth for the Ozma session
protocol. Rust bindings are generated at build time by the
`ozma-protocol-proto` crate in the runtime; Python and other language bindings
are generated from the same files. The runtime mounts this directory at
`sdk/spec/proto`.

SDK CI runs `./scripts/check-proto.sh` from a full clone with release tags and
Buf 1.47.2. The root `buf.yaml` sets STANDARD lint and WIRE_JSON compatibility.

- **Floor.** `baseline.bin` is a `FileDescriptorSet` built from all 14 proto
  files in the pinned `release` (currently `v0.1.0-dev.12`). The check rebuilds
  it from that tag and fails if the bytes differ.
- **Floor must advance.** The pin must name the newest release tag before
  `HEAD`. After a tag is pushed, the next commit fails until the pin and
  `baseline.bin` are advanced to it. A tag on `HEAD` must equal `v$(cat VERSION)`.
- **Earlier floors stay checked.** The candidate is also checked against every
  reachable `v*` tag, so neither advancing the pin nor a later release can
  hide removal of a field from any published snapshot.

To advance the floor, build the tagged sources with the SDK module root:
`git archive <tag> spec/proto | tar -x -C <dir>`, copy `buf.yaml` there, run
`buf build --as-file-descriptor-set -o baseline.bin` (source info retained),
and update `release=` in the check in the same PR. The runtime helper from older
Ozma checkouts omits source info and must not be used for this artifact.
`scripts/test_release_checks.py proto` exercises these failure modes in
scratch clones.

## Existing timestamp and error conventions

`TransportCandidate.expires_at` and `SessionOffer.expires_at` are absolute
Unix milliseconds. The current session offer requires a nonzero expiry.
`Participant.last_seen` and `ConsentRequest.created_at`/`expires_at` use
Unix seconds, as does `DiagnosticReport.generated_at`. `Session` timestamp
fields ending in `_micros` use Unix microseconds. `ids.proto` wrappers are
available for profiles that select them; existing scalar fields retain their
wire types. In scene messages a numeric `node_id` names a scene node, not the
string identity of an Ozma runtime node. Interpret numeric pointer buttons
using the event binding's `PointerButton` values.

`ApiError.code` is an open string. The core mapping is lower snake case
after removing `ERROR_CODE_`, except `UNAUTHENTICATED` and
`PERMISSION_DENIED`, which use the established API spellings `unauthorized`
and `forbidden`. `UNSPECIFIED` has no required string. Portable-app denial
codes are a separate contract: gateways map core `unauthorized` (gRPC-style
`UNAUTHENTICATED`) to portable-app `unauthenticated`, and core `forbidden`
(`PERMISSION_DENIED`) to portable-app `unauthorized`. Do not forward the core
string as a portable-app denial reason.

## Layout

```text
spec/proto/ozma/v1/
  version.proto      # ProtocolVersion, WireFormat
  ids.proto          # NodeId, SessionId, ClientId, TrackId, DisplayId
  error.proto        # ApiError, ErrorCode
  capability.proto   # NodeCapabilities and media/format types
  transport.proto    # TransportMode, channels, TransportInfo, SessionOffer
  session.proto      # Session, SessionSpec, consent, SessionEvent
  display.proto      # DisplayMethod, capabilities, virtual displays, DisplayEvent
  scene.proto        # SceneSnapshot, SceneCommit, SceneNode, SceneOp
  data.proto         # DisplayDefinition, FieldDef, DataUpdate, FieldValue
  action.proto       # ActionDef, ActionInvoke, InteractionEvent
  input.proto        # InputEvent, latency probes, KeyframeRequest
  aperture.proto     # Aperture policy frames, proposals, receipts
  diagnostics.proto  # DiagnosticReport, RuntimeMetrics
  control.proto      # Hello, HelloAck, ControlMessage and control envelopes
```

All files use `package ozma.v1` and proto3.

## Conventions

- Field and enum numbers are part of the wire contract. Never reuse a number
  after removing a field or value; reserve it instead.
- Use `snake_case` for fields and `UPPER_SNAKE_CASE` for enum values. The zero
  enum value is always `*_UNSPECIFIED`.
- Use `optional` when field presence is meaningful (for example negotiated
  values and nullable scene structure).
- Use `oneof` for polymorphic content: scene node content, scene operations,
  field values, input events, and the control envelope.
- JSON is carried as `bytes` for display definitions, definition patches,
  structured error details, and action parameter schemas and values. The
  surrounding steady-state envelopes are protobuf.
- New channel kinds are appended after existing values so channel identifiers
  do not shift.
- `Hello` and `HelloAck` are always JSON; `HelloAck.wire_format` selects the
  encoding for every later control message.
- File moves are allowed when the fully-qualified message name is unchanged;
  `buf breaking` runs with `WIRE_JSON`.

## Related crates (runtime `ozmalabs/ozma`)

- `ozma-protocol-proto` — generated prost and pbjson bindings, plus the embedded
  `FileDescriptorSet`.
- `ozma-protocol` — hand-written domain types and the legacy JSON control
  model. These are converted to and from the generated types.
