# Ozma SDK

> **Easy things automatic. Hard things easy. Amazing things possible.**

**MIT-licensed specifications, schemas and authoring libraries for building
Ozma widgets, applications, modules, device definitions and clients — in any
language.**

Ozma Fabric connects scoped services, resources and transports. Software-defined
KVM routing is one application. The runtime (controller, nodes, agents)
is AGPL-3.0; this repository is the *interface*, deliberately permissive so
third parties can build on Ozma without adopting the runtime's license.

## One application, multiple interfaces

An Ozma application defines state and tasks independently of the controls used
to operate it. For example, selecting a node changes local state. Activating
that node is a separate service request. Changing the layout, restoring a
draft or navigating a list must never send that request.

The [application and interaction draft](spec/prose/profiles/application-interaction.md)
defines how those pieces fit together:

| Layer | What it describes |
|---|---|
| Application IR | Typed state, who owns it, and tasks bound to specific service operations |
| Interaction IR | Local edits, explicit invocations, results and failures |
| Presentation hints | Optional labels, ordering, controls and key bindings |
| Host presentation | Native Ozma widgets, a browser interface, terminal views or CLI commands |

The goal is to run the same Rust application core in native, terminal and
command-line hosts and **locally in the browser via WebAssembly**. A live view
of a remote application is a separate deployment option. The optional
[WebMCP bridge](spec/prose/profiles/webmcp.md) exposes selected tasks to browser
tools; it does not grant permission to run them.

### Try the shared interaction example

From the repository root, with Rust and Cargo installed:

```sh
cargo test --locked --manifest-path rust/ozma-interaction/Cargo.toml --test hosts
```

The [host tests](rust/ozma-interaction/tests/hosts.rs) read the same
[application, hints and interaction trace](conformance/golden/application-interaction.json).
They check wire round trips and demonstrate how a `clap` command and a
`ratatui` selection resolve to the same task. For graphical applications,
start with the [widget and app quickstart](examples/authoring/README.md).

### Proposed: interface intent and framework translation

The next design step separates **requirements** from preferences. An app
could require playback status and its target to remain visible together,
prefer a physical volume control and allow status on a second display. The
host and theme would choose a suitable presentation and report requirements
they cannot meet. Mirroring status would not give a second operator control.

The proposed adapters cover both static definitions (HTML forms and Qt
Designer files) and live applications (starting with Svelte and the DOM).
Import and export would be assessed separately. A translation must say
whether it runs independently, relies on the original application for actions,
or provides a read-only snapshot. Recovering the original markup alone does
not prove that the translated controls behave the same way.

These capabilities are under review, not part of the current SDK release.

## Status

Start with the [building blocks and qualification plan](docs/contract-coherence.md)
for a map of public interfaces, compatibility rules and cross-profile tests.
The [SDK delivery DAG](docs/sdk-delivery-dag.md) tracks owners, dependencies,
acceptance evidence and release order across consumers.

The [portable application delivery plan](docs/portable-app-roadmap.md) tracks
manifest compatibility, shared provider tests and planned client tooling.

The [Ozma Data Services draft](spec/prose/profiles/ozmads.md) and
[SDK roadmap](docs/ozmads-roadmap.md) propose a common contract for file,
database, stream and computed views across independent providers.

Pin the specifications to an SDK tag; see [VERSION](VERSION). The runtime
([`ozmalabs/ozma`](https://github.com/ozmalabs/ozma)) consumes them through the
`sdk/` submodule. See [`spec/README.md`](spec/README.md) for the rules.

**Implementation targets:** the [reference index](spec/README.md) identifies
contract revisions, encoded boundaries and evidence by profile.
**Available here:** TypeScript protocol bindings, Python contract and authoring
tools, [draft Rust interaction types](rust/ozma-interaction/), examples and
conformance fixtures.
**Qualification targets:** Fabric assurance, provider commissioning and other
draft profiles have only the evidence listed in the index.

```
spec/
  proto/ozma/v1/      Canonical protobuf protocol (14 files, package ozma.v1)
  proto/baseline.bin  buf breaking baseline
  schemas/device/     Device IR and partial-import JSON Schemas
  schemas/display/    Widget IR, display definition, application graph, asset
                      packs, fonts, sources, reports, vibe
  schemas/runtime/    Portable application runtime envelope
  registry.json       Every org.ozma.*/N schema id, owner and status
  prose/              Device IR, display platform, widget and app authoring specs
  prose/protocol/     Wire protocol prose (HID, discovery, video, audio, OTA)
  openapi/            Reviewed controller HTTP subset; node snapshot pending; controller API coverage notes
rust/                 Draft ozma-interaction wire types for native and WASM
typescript/           @ozma/sdk: committed protobuf-es bindings, tests (M3)
python/               Installable Python contract bindings and local context client
kotlin/ cpp/          Reserved for planned generated packages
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

[`typescript/`](typescript/README.md) contains the unpublished local package
`@ozma/sdk` (MIT), with generated `protobuf-es` bindings for `ozma.v1`.
It is not available from public npm. Install from a pinned SDK checkout and
follow the local package instructions in the TypeScript guide. Generated
modules are committed, so consumers do not need `buf`.

```ts
import { create, toBinary } from "@bufbuild/protobuf";
import { HelloSchema, WireFormat } from "@ozma/sdk";
```

Codegen is pinned (`buf` 1.47.2, `protoc-gen-es` 2.13.0) and CI regenerates and
fails on drift. Never hand-edit `typescript/src/gen`.

## Python

Install the [Python bindings](python/README.md) from the `python/` directory
of a pinned SDK checkout. The package includes the native read-only repository
context declaration and shared graph-only inference artifacts.

## Using the SDK from the Ozma repository

For authoring and clean-checkout setup, see the [widget set and app quickstart](examples/authoring/README.md); its validator checks Widget IR, logical window composition and binding references offline. For service clients, follow the reviewed [web-service profile](spec/prose/profiles/web-service.md) and its [TypeScript example](spec/prose/profiles/web-service.md#consumer-and-evidence); routes and effects come from trusted bindings, not inferred operation names. For device claims, start with the [characterization examples](examples/device-characterization/) and [profile](spec/prose/profiles/device-characterization.md), then run `python3 -m unittest conformance.suites.device.test_characterization -v`. For providers, use the [Python repository-context client guide](python/README.md) and its isolated SDK/provider environment command; passing that fixture does not qualify unrelated provider operations. TypeScript and Python packages are local checkout installs only; see the package install notes above and in [Python](python/README.md).

The SDK is mounted in `ozmalabs/ozma` as the `sdk/` git submodule, pinned to a
reviewed commit. Contributors change contracts here, then bump the submodule there.

## Further reading

- [Specification index](spec/README.md) — profile revisions and qualification evidence.
- [Application authoring](spec/prose/profiles/app-authoring.md) — required semantics and presentation alternatives.
- [Web services](spec/prose/profiles/web-service.md) — HTTP requests and server-sent events.
- [Portable application runtime](spec/prose/profiles/portable-app-runtime.md) — application packaging and host contracts.
