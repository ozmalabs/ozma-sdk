# Ozma SDK

**MIT-licensed specifications, schemas and authoring libraries for building
Ozma widgets, applications, modules, device definitions and clients — in any
language.**

Ozma is a software-defined KVM fabric. The runtime (controller, nodes, agents)
is AGPL-3.0; this repository is the *interface*, deliberately permissive so
third parties can build on Ozma without adopting the runtime's license.

## Status

Pin the specifications to an SDK tag; see [VERSION](VERSION). The runtime
([`ozmalabs/ozma`](https://github.com/ozmalabs/ozma)) consumes them through the
`sdk/` submodule. See [`spec/README.md`](spec/README.md) for the rules.

```
spec/
  proto/ozma/v1/      Canonical protobuf protocol (14 files, package ozma.v1)
  proto/baseline.bin  buf breaking baseline
  schemas/device/     Device IR and partial-import JSON Schemas
  schemas/display/    Widget IR, display definition, application graph, asset
                      packs, fonts, sources, reports, vibe
  registry.json       Every org.ozma.*/N schema id, owner and status
  prose/              Device IR, display platform, widget and app authoring specs
  prose/protocol/     Wire protocol prose (HID, discovery, video, audio, OTA)
  openapi/            Published node and controller API snapshots (planned)
rust/                 Contract crates and an ergonomic client (M2)
typescript/           @ozma/sdk: committed protobuf-es bindings, tests (M3)
python/               ozma-sdk package (M3)
kotlin/ cpp/          Generated bindings (M3)
tools/                Validators, importers, codegen (M4)
conformance/          Golden vectors and language-agnostic suites
examples/             Widget, app, module, device and client examples
docs/                 Authoring guides
```

The reference index distinguishes existing contracts from draft profiles and
records the qualification evidence for each. SDK reference and language
package releases are separate; see the TypeScript package for its version.

## Licensing

MIT — see [LICENSE](LICENSE). The Ozma runtime remains AGPL-3.0. The SDK never
depends on AGPL code; the runtime consumes the SDK.

## TypeScript

[`typescript/`](typescript/README.md) publishes `@ozma/sdk` (MIT) with generated
`protobuf-es` bindings for `ozma.v1`. Generated modules are committed, so
consumers do not need `buf`:

```bash
npm install @ozma/sdk @bufbuild/protobuf
```

```ts
import { create, toBinary } from "@bufbuild/protobuf";
import { HelloSchema, WireFormat } from "@ozma/sdk";
```

Codegen is pinned (`buf` 1.47.2, `protoc-gen-es` 2.13.0) and CI regenerates and
fails on drift. Never hand-edit `typescript/src/gen`.

## Using the SDK from the Ozma repository

For authoring, see the [widget set and app quickstart](examples/authoring/README.md).
The draft package validator checks Widget IR, logical window composition and
binding references without a running controller.

The SDK is mounted in `ozmalabs/ozma` as the `sdk/` git submodule, pinned to a
release tag. Contributors change contracts here, then bump the submodule there.

## Roadmap

See the specification in the main repository:
`internal/specs/sdk.ozma-sdk.md` (M0–M5).
