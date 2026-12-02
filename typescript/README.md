# `@ozma/sdk` — TypeScript bindings

MIT-licensed TypeScript bindings for the Ozma `ozma.v1` protobuf protocol.
Generated code is committed, so consumers do not need `buf` or
`protoc-gen-es`; they only need the `@bufbuild/protobuf` runtime.

## Install

```bash
npm install @ozma/sdk @bufbuild/protobuf
```

## Use

```ts
import { create, toBinary } from "@bufbuild/protobuf";
import { HelloSchema, ProtocolVersionSchema, WireFormat } from "@ozma/sdk";

const hello = create(HelloSchema, {
  sessionId: "session-1",
  token: credential,
  protocol: create(ProtocolVersionSchema, { major: 1, minor: 0 }),
  wireFormats: [WireFormat.PROTOBUF],
});

const framed = toBinary(HelloSchema, hello);
```

Generated modules are re-exported from the package root. Use `toJson` /
`fromJson` for proto JSON, `toBinary` / `fromBinary` for the wire format, and
`create` to construct messages.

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
