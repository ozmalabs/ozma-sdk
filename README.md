# Ozma SDK

**MIT-licensed specifications, schemas and authoring libraries for building
Ozma widgets, applications, modules, device definitions and clients — in any
language.**

Ozma is a software-defined KVM fabric. The runtime (controller, nodes, agents)
is AGPL-3.0; this repository is the *interface*, deliberately permissive so
third parties can build on Ozma without adopting the runtime's license.

## Status

Bootstrap. The canonical contracts currently live in the main
[`ozmalabs/ozma`](https://github.com/ozmalabs/ozma) repository and are being
moved here under `internal/specs/sdk.ozma-sdk.md`. The planned layout:

```
spec/
  proto/ozma/v1/     Canonical protobuf protocol (13 files)
  schemas/           Device IR, widget IR, display definition, application graph,
                     remote UI IR, asset packs, fonts, reports
  prose/             IR and authoring specifications
  registry.json      Every org.ozma.*/N schema id, owner and status
  openapi/           Published node and controller API snapshots
rust/                Contract crates and an ergonomic client
typescript/          @ozma/sdk and generated protocol types
python/              ozma-sdk package
kotlin/ cpp/         Generated bindings
tools/               Validators, importers, codegen
conformance/         Golden vectors and language-agnostic suites
examples/            Widget, app, module, device and client examples
docs/                Authoring guides
```

## Licensing

MIT — see [LICENSE](LICENSE). The Ozma runtime remains AGPL-3.0. The SDK never
depends on AGPL code; the runtime consumes the SDK.

## Using the SDK from the Ozma repository

The SDK is mounted in `ozmalabs/ozma` as the `sdk/` git submodule, pinned to a
release tag. Contributors change contracts here, then bump the submodule there.

## Roadmap

See the specification in the main repository:
`internal/specs/sdk.ozma-sdk.md` (M0–M5).
