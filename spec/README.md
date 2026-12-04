# `spec/` — canonical Ozma interface contracts

Everything in this directory is **canonical**. The AGPL runtime
([`ozmalabs/ozma`](https://github.com/ozmalabs/ozma)) consumes it through the
`sdk/` submodule and must not keep its own editable copy.

| Path | What it is | Consumed by |
|---|---|---|
| `proto/ozma/v1/*.proto` | Protobuf session protocol (`ozma.v1`, 14 files) | `ozma-protocol-proto` (Rust), `controller/proto_gen` (Python) |
| `proto/baseline.bin` | Last released `FileDescriptorSet` for `buf breaking` | runtime CI |
| `schemas/device/` | Device IR and partial-import JSON Schemas | `ozma-device-ir`, importers, controller |
| `prose/device-firmware-provenance.md` | Optional firmware methods, builds, security provenance, and version transitions in Device IR | device database, update planning |
| `schemas/device/firmware-manifest-v1.schema.json` | Target-bound Core + HAL + feature-module composition manifest | firmware builders and runtimes |
| `schemas/device/device-hal-request-v1.schema.json` | Typed, bounded request/result contract between firmware modules and target HALs | firmware runtimes and HALs |
| `schemas/display/` | Widget IR, physical scene, remote UI IR, display definition, application graph, font, source, report, vibe, asset pack | `ozma-display-ir`, renderer, controller |
| `registry.json` | Authoritative list of `org.ozma.*` schema ids with owner and status | drift CI, validators |
| `prose/` | IR, display-platform and authoring specifications | humans |
| `prose/protocol/` | Wire protocol prose (HID, discovery, video, audio, OTA) | humans |
| `prose/transport.quic-turn.md` | QUIC/TURN candidate and relay transport specification | humans, implementers |
| `prose/device-firmware-core.md` | Device IR, target HAL, Core, feature-module composition and conformance contract | firmware runtimes, builders |
| `../conformance/golden/device-firmware-manifest-v1.json` | Initial shared Core/HAL/module acceptance vectors | firmware runtimes, builders |
| `../conformance/golden/device-hal-request-v1.json` | Device HAL v1 typed request/result acceptance vectors | firmware runtimes, target HALs |

## Rules

1. **Edit here, not in the runtime.** A change lands as a commit in this
   repository, a new tag, then a submodule bump in `ozma`.
2. **Proto:** package `ozma.v1`, proto3, `buf lint`/`buf format` clean.
   `buf breaking` runs against `proto/baseline.bin`; field numbers are reserved
   and never reused. Regenerate `baseline.bin` only for a deliberate release.
3. **Schemas:** each `org.ozma.<name>/N` id is registered in `registry.json`.
   `draft` ids may change; `stable` ids only gain optional fields; a breaking
   change is a new `/N`.
4. **Licence:** MIT. Files moved from the runtime were relicensed by the
   copyright holder; keep the SPDX header on source files.
5. **No runtime code.** Only contracts, schemas, prose and thin
   validators/codegen live here.

## Provenance

`proto/`, `schemas/` and the authoring prose were moved from `ozmalabs/ozma` at
runtime commit `a1291ff8f` (2026-12-02) and relicensed MIT by the copyright
holder. `prose/protocol/` came from the retired `ozmalabs/protocol` submodule.
See `../NOTICE`.
