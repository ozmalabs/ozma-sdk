# `@ozma/sdk` — TypeScript bindings

MIT-licensed TypeScript bindings for the Ozma `ozma.v1` protobuf protocol.
Generated code is committed, so consumers do not need `buf` or
`protoc-gen-es`; they only need the `@bufbuild/protobuf` runtime.

## Install

`@ozma/sdk` is not published to public npm. From a pinned SDK checkout, build
and pack the local package, then install that tarball in your application:

```bash
cd typescript
npm ci
npm run build
npm pack
# In the consuming application, use the generated ../ozma-sdk-*.tgz path:
npm install /path/to/ozma-sdk-0.1.0-dev.13.tgz @bufbuild/protobuf@^2.17.0
```

CI verifies a packed archive by installing it in a clean temporary directory;
see [the workflow](../.github/workflows/typescript.yml). This local check does
not imply public publication or release qualification.

## Use

Send `Hello` and `HelloAck` as JSON. If `HelloAck.wire_format` selects
protobuf, use it for subsequent control messages, such as this `Ping`
([control protocol](../spec/proto/ozma/v1/control.proto#L5-L7)).

```ts
import { create, toBinary } from "@bufbuild/protobuf";
import { ControlMessageSchema, PingSchema } from "@ozma/sdk";

const message = create(ControlMessageSchema, {
  message: { case: "ping", value: create(PingSchema, { nonce: 42n }) },
});

const payload = toBinary(ControlMessageSchema, message);
```

`toBinary` returns the protobuf payload. The transport adds framing. On
receive, pass the unframed payload to `fromBinary`.

The package root re-exports the generated modules. Use `create` to construct
messages. `toJson` and `fromJson` use ProtoJSON, which differs from the
runtime's negotiated JSON control format.

## Version and provenance

The package version equals the SDK snapshot in [`VERSION`](../VERSION).
`@ozma/sdk` is not published to public npm. When tag `v<VERSION>` exists, CI
requires the packaged sources, proto files, `buf.gen.yaml`, `tsconfig.json`
and the package manifest and lockfile (apart from their version fields) to equal
that tag, so `0.1.0-dev.11` means "bindings of `v0.1.0-dev.11`". Changing the
bindings after a tag requires advancing `VERSION` to the snapshot being
prepared. The check needs a full clone with tags. CI also packs the package and requires every file in the archive to
match the committed `src/` and fresh `dist/` build exactly
(`scripts/check-ts-package.py`; negative cases in
`scripts/test_release_checks.py package`).

## Development

Toolchain is pinned for reproducible output:

| Tool | Version |
|---|---|
| `buf` | 1.47.2 |
| `@bufbuild/protoc-gen-es` | 2.13.0 (last release supporting Node 20) |
| `@bufbuild/protobuf` | `^2.17.0` |
| TypeScript | 5.9.3 |

```bash
cd typescript
npm ci
npm run generate   # writes src/gen/ozma/v1/*.ts
npm run build      # writes dist/
npm test
```

`npm run generate` expects `buf` on `PATH` and runs from the repository root
against `spec/proto`. The generator options live in `../buf.gen.yaml`
(`target=ts`, `import_extension=js` so Node ESM output is directly runnable).

`scripts/check-generated.sh` regenerates and fails if `src/gen` differs from
the committed files; CI runs it on every change. Never hand-edit `src/gen`.

## OzmaSpan (experimental draft 1)

For [org.ozma.span/1](../spec/prose/core/span.md), `emitSpan(observation)`
validates a `SpanObservation` and returns JSON text. Supply all IDs, graph
pins, timestamps (decimal strings) and causal links explicitly. Use
`validateSpanJson(text)` on the wire to catch duplicate member names, or
`validateSpan(value)` for decoded objects. Both return a detached record.
`spanKey(record)` formats its scoped key. Invalid inputs throw.

`validateSpanCaptureJson(text)` and `validateSpanCapture(value)` accept a
local JSON array, retain first-seen order, collapse identical retransmissions
and reject conflicting keys and causal cycles. Member order is immaterial;
array order is preserved. Missing predecessors remain unresolved. Bound input
size before parsing: the helpers hold the capture in memory. They perform no
graph lookup, authorization, collection or dispatch.

From `typescript/` after `npm ci`:

```sh
npm test  # builds the package and exercises the shared golden vectors
# Optional external publishing fixture (submit, revise, submit, approve, index_ok):
OZMA_SPAN_CAPTURE=/path/to/capture.json npm test
# Synthetic machine journey: failed conversion, recovery, retry and verification
npx --no-install tsx examples/span-machine.ts > span-ts.json
```

## Web services (draft)

`webService` binds a reviewed service declaration to same-origin HTTP JSON
requests and snapshot SSE event validation. See the [service profile and Ozagia
example](../spec/prose/profiles/web-service.md) for the session and approval contract.

## WebMCP (draft)

`webMcpBinding` exports one reviewed Ozma task or binds a matching live browser
tool. See the [profile and usage](../spec/prose/profiles/webmcp.md) for the
required validator, authorization callbacks, browser API variants and lifetime.
